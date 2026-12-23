"""Map camera. xiaomi_home gives the device and map object name; a legacy Mi-account
session (options flow) mints the file URL, which xiaomi_home's OAuth API can't."""
import logging
import time
from datetime import timedelta

import aiohttp
from homeassistant.components.camera import Camera
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.helper_integration import async_remove_helper_devices

from . import VERSION
from .map import MapImage, decrypt, describe, parse_position
from .micloud import MiCloud

_LOGGER = logging.getLogger(__name__)
MAP_SIID, MAP_OBJ_PIID, POS_PIID, MAP3D_PIID = 10, 1, 4, 9  # d102gl: vacuum-map / map-obj-name /
# vacuum-position / map-3d-info
TICK = timedelta(seconds=2)
MAP_REFRESH_S = 600         # docked/idle: re-download the map file this often
MAP_REFRESH_ACTIVE_S = 120  # cleaning: the map and the path grow
POS_ACTIVE_S, POS_IDLE_S = 4, 300  # p10.4 poll while cleaning/returning, else
ACTIVE_STATES = {"cleaning", "returning"}
FAIL_BACKOFF_S = 600  # map download failed: don't re-probe every minute
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=60)  # position polling waits for the download
# Legacy Mi-account API routes (https://<region>.api.io.mi.com/app<path>), tried in order.
# The same routes on xiaomi_home's OAuth host (de.ha.api.io.mi.com) all answer 404 (v0.1.1).
URL_PATHS = [
    "/v2/home/get_interim_file_url",      # xiaomi-vac: JSON-map family (d102gl)
    "/v2/home/get_interim_file_url_pro",  # xiaomi-vac: ijai
    "/home/getmapfileurl",                # Cloud Map Extractor: older Xiaomi/Roborock
]


async def async_setup_entry(hass, entry, async_add_entities):
    xh_id = entry.data["xiaomi_home_entry_id"]
    server = hass.data["xiaomi_home"]["miot_clients"][xh_id].cloud_server
    device = dr.async_get(hass).async_get_device_by_identifier(
        ("xiaomi_home", f"{server}_{entry.data['did']}"), xh_id)
    # A device belongs to one config entry since HA 2026.8, so <= 0.3.4 (which reused Xiaomi
    # Home's identifier) ended up with a duplicate device: move the camera off it and drop it.
    async_remove_helper_devices(hass, helper_config_entry_id=entry.entry_id,
                                source_device_id=device.id if device else None,
                                remove_all_devices=True)
    async_add_entities([MapCamera(hass, entry, device)])


def _parse_map(raw: bytes, model: str, did: str) -> tuple[MapImage, dict]:
    """Decrypt + draw: too slow for the event loop."""
    data = decrypt(raw, model, did)
    return MapImage(data), describe(data)


class MapCamera(Camera):
    _attr_has_entity_name = True
    _attr_translation_key = "map"  # name: translations/*.json
    _attr_frame_interval = 2  # MJPEG ("live" view): resend the cached frame every 2 s
    # Change every few seconds while cleaning: keep them out of the recorder.
    _unrecorded_attributes = frozenset({"robot_position_raw", "robot_position", "attempts",
                                        "map_keys", "map_3d_info"})

    def __init__(self, hass, entry, device):
        super().__init__()
        self.content_type = "image/png"  # after super(), which sets image/jpeg
        self.device_entry = device  # Xiaomi Home's own device
        self._entry = entry
        self._d = entry.data
        self._attr_unique_id = f"{entry.data['did']}_map"
        self._img: bytes | None = None
        self._drawn = None  # (map, robot) that _img shows
        self._map: MapImage | None = None
        self._robot = None
        self._obj: str | None = None  # p10.1, last seen
        self._map_due = self._pos_due = 0.0  # monotonic deadlines
        self._was_active = False
        self._busy = False
        self._vacuum: str | None = None  # registry id of xiaomi_home's vacuum entity (survives renames)
        self._found: str | None = None  # URL path that worked
        self._mi: MiCloud | None = None
        if sess := entry.options.get("session"):  # saved by the options flow's login
            self._mi = MiCloud()
            self._mi.restore(sess)
        self._blocked: str | None = None  # needs a new login via Configure: stop retrying
        # HA's own integration page shows the version from the last restart, so show the real one.
        self._attr_extra_state_attributes = {"version": VERSION}

    def _client(self):
        # Look up every time: a xiaomi_home reload replaces the client object.
        return self.hass.data["xiaomi_home"]["miot_clients"][self._d["xiaomi_home_entry_id"]]

    def _redact(self, v):
        """Map object names embed the Mi account uid; every HA user can read attributes."""
        uid = self._d.get("uid")
        return v.replace(str(uid), "<uid>") if uid and isinstance(v, str) else v

    async def _login(self) -> None:
        if self._mi is None:
            raise RuntimeError("No Mi account set: Settings > Devices & services > "
                               "Xiaomi X20 Pro Map > Configure, log in there")
        if self._blocked:
            raise RuntimeError(self._blocked)
        if self._mi.logged_in:
            return
        # Expired session: renew with the passToken. A password login could need a captcha
        # or 2FA, which only the options flow can show, so never try one here.
        if not await self.hass.async_add_executor_job(self._mi.refresh):
            self._blocked = ("Mi session expired and could not be renewed: open Configure on "
                             "Xiaomi X20 Pro Map and log in again")
            raise RuntimeError(self._blocked)
        # Keep it over a restart: Xiaomi may have replaced the passToken.
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, "session": self._mi.session()})

    async def _file_url(self, names) -> tuple[str, str]:
        """First (url, name) that works; every attempt is kept in the 'attempts' attribute."""
        await self._login()
        server = self._client().cloud_server
        attempts, renewed = [], False
        for path in sorted(URL_PATHS, key=lambda p: p != self._found):  # last good one first
            for name in names:
                job = self._mi.call, server, path, {"obj_name": name}
                status, res = await self.hass.async_add_executor_job(*job)
                if status == 401 and not renewed:  # session expired: renew it, ask again
                    renewed = True
                    self._mi.logout()
                    await self._login()
                    status, res = await self.hass.async_add_executor_job(*job)
                result = res.get("result") if isinstance(res, dict) else None
                url = result.get("url") if isinstance(result, dict) else None
                if url:
                    self._found = path
                    self._attr_extra_state_attributes["file_url_endpoint"] = f"{server} {path}"
                    return url, name
                if isinstance(res, dict):  # never echo a result: it may hold a signed URL
                    res = f"code {res.get('code')} {res.get('message', '')}"
                attempts.append(self._redact(f"{path} {name}: {status} {res}"))
                if status in (401, 404):
                    break
        self._attr_extra_state_attributes["attempts"] = attempts
        raise RuntimeError(f"no file URL endpoint worked ({len(attempts)} attempts, see 'attempts')")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        did, entry_id = self._d["did"], self._d["xiaomi_home_entry_id"]
        if self.device_entry:
            self._vacuum = next((e.id for e in er.async_entries_for_device(
                er.async_get(self.hass), self.device_entry.id) if e.domain == "vacuum"), None)
        # Push updates, if xiaomi_home's cloud MQTT forwards p10.4. MIoTDevice.sub_property
        # keeps a handler list, so this doesn't replace xiaomi_home's own subscriber.
        # ponytail: lost if xiaomi_home reloads (new device objects); polling still runs.
        miot_dev = next((d for d in self.hass.data["xiaomi_home"]["devices"].get(entry_id, [])
                         if d.did == did), None)
        if miot_dev:
            sub = miot_dev.sub_property(self._on_push, MAP_SIID, POS_PIID)
            self.async_on_remove(lambda: miot_dev.unsub_property(MAP_SIID, POS_PIID, sub))
        self.async_on_remove(async_track_time_interval(self.hass, self._tick, TICK))
        # In the background: the first download must not hold up HA's startup.
        self._entry.async_create_background_task(self.hass, self._tick(), "x20 map first fetch")

    def _on_push(self, params: dict, _ctx) -> None:
        self.hass.loop.call_soon_threadsafe(self._push_position, params.get("value"))

    @callback
    def _push_position(self, raw) -> None:
        if self._set_robot(raw):
            self.async_write_ha_state()

    def _set_robot(self, raw) -> bool:
        """Store a p10.4 value; True if it changed."""
        attrs = self._attr_extra_state_attributes
        if raw is None or raw == attrs.get("robot_position_raw"):
            return False
        attrs["robot_position_raw"] = raw
        self._robot = parse_position(raw)
        attrs["robot_position"] = (dict(zip(("x", "y", "yaw"), self._robot))
                                   if self._robot else "unparsed")
        return True

    async def _poll_props(self) -> bool:
        """Read p10.1 + p10.4 in one request. True if there's something new to show."""
        did = self._d["did"]
        try:
            res = await self._client().miot_http.get_props_async([
                {"did": did, "siid": MAP_SIID, "piid": MAP_OBJ_PIID},
                {"did": did, "siid": MAP_SIID, "piid": POS_PIID}])
        except Exception as ex:  # noqa: BLE001 - next poll tries again
            err = str(ex) or type(ex).__name__
            new = err != self._attr_extra_state_attributes.get("position_error")
            self._attr_extra_state_attributes["position_error"] = err
            return new
        recovered = self._attr_extra_state_attributes.pop("position_error", None) is not None
        vals = {r.get("piid"): r.get("value") for r in res or [] if r.get("code", 0) == 0}
        if (obj := vals.get(MAP_OBJ_PIID)) and obj != self._obj:
            if self._obj is not None:
                self._map_due = 0  # robot uploaded a different map object
            self._obj = obj
            self._attr_extra_state_attributes["map_obj_name"] = self._redact(obj)
        return self._set_robot(vals.get(POS_PIID)) or recovered

    async def _fetch_map(self) -> None:
        did, uid = self._d["did"], self._d["uid"]
        # p10.1 first; then the "<uid>/<did>/<slot>" names xiaomi-vac guesses.
        names = list(dict.fromkeys(c for c in (self._obj, f"{uid}/{did}/0", f"{uid}/{did}/1") if c))
        url, name = await self._file_url(names)
        try:
            async with async_get_clientsession(self.hass).get(url, timeout=DOWNLOAD_TIMEOUT) as r:
                r.raise_for_status()
                raw = await r.read()
        except (aiohttp.ClientError, TimeoutError) as ex:  # str(ex) can carry the signed URL: keep it out
            status = getattr(ex, "status", "")
            raise RuntimeError(f"map download failed: {type(ex).__name__} {status}".rstrip()) from None
        self._map, keys = await self.hass.async_add_executor_job(
            _parse_map, raw, self._d["model"], did)
        attrs = self._attr_extra_state_attributes
        attrs["obj_name_used"] = self._redact(name)
        # Diagnostics while the furniture format is unknown (docs/research.md, open questions).
        attrs["map_keys"] = {k: self._redact(v) for k, v in keys.items()}
        try:
            res = await self._client().miot_http.get_props_async(
                [{"did": did, "siid": MAP_SIID, "piid": MAP3D_PIID}])
            attrs["map_3d_info"] = self._redact((res or [{}])[0].get("value"))
        except Exception as ex:  # noqa: BLE001 - diagnostics only
            attrs["map_3d_info"] = f"error: {ex}"

    async def _tick(self, _now=None) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            now = time.monotonic()
            vacuum = self._vacuum and er.async_resolve_entity_id(er.async_get(self.hass), self._vacuum)
            state = self.hass.states.get(vacuum) if vacuum else None
            active = bool(state and state.state in ACTIVE_STATES)
            changed = active != self._was_active
            if changed:
                self._pos_due = 0  # switch poll rate now
                if self._was_active:
                    self._map_due = 0  # clean finished: fetch the final map + path
            self._was_active = active
            self._attr_extra_state_attributes["live"] = active

            if now >= self._pos_due:
                self._pos_due = now + (POS_ACTIVE_S if active else POS_IDLE_S)
                changed |= await self._poll_props()
            if now >= self._map_due:
                self._map_due = now + (MAP_REFRESH_ACTIVE_S if active else MAP_REFRESH_S)
                try:
                    await self._fetch_map()
                    self._attr_extra_state_attributes.pop("error", None)
                    self._attr_extra_state_attributes.pop("attempts", None)
                except Exception as ex:  # noqa: BLE001 - keep the last good map
                    err = str(ex) or type(ex).__name__
                    if err != self._attr_extra_state_attributes.get("error"):  # once, not every retry
                        _LOGGER.warning("map fetch failed: %s", err)
                    self._attr_extra_state_attributes["error"] = err
                    self._map_due = now + FAIL_BACKOFF_S
                changed = True
            if changed:
                self.async_write_ha_state()
        finally:
            self._busy = False

    async def async_camera_image(self, width=None, height=None) -> bytes | None:
        # Drawn only when someone looks, and only if the map or the robot changed since.
        want = self._map, self._robot
        if self._map and want != self._drawn:
            img = await self.hass.async_add_executor_job(self._map.png, self._robot)
            self._img, self._drawn = img, want
        return self._img
