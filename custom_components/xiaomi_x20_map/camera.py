"""Map camera. xiaomi_home gives the device and map object name; a legacy Mi-account
session (options flow) mints the file URL, which xiaomi_home's OAuth API can't."""
import logging
import re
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
from .map import MapImage, decrypt, object_name
from .micloud import MiCloud

_LOGGER = logging.getLogger(__name__)
MAP_OBJ = 10, 1  # d102gl: vacuum-map / map-obj-name
TICK = timedelta(seconds=2)
# The robot announces every upload (about every 10 s while cleaning, none while docked).
# These timers only matter if that push gets lost.
MAP_REFRESH_S = 3600
MAP_REFRESH_ACTIVE_S = 120
ACTIVE_STATES = {"cleaning", "returning"}
FAIL_BACKOFF_S = 600  # map download failed: don't re-probe every minute
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=60)
MAX_DOWNLOAD_BYTES = 4 << 20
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


def _parse_map(raw: bytearray, model: str, did: str) -> MapImage:
    """Decrypt + draw: too slow for the event loop."""
    return MapImage(decrypt(raw, model, did))


class MapCamera(Camera):
    _attr_has_entity_name = True
    _attr_translation_key = "map"  # name: translations/*.json
    _attr_frame_interval = 2  # MJPEG ("live" view): resend the cached frame every 2 s
    # Big or changing every few seconds: keep them out of the recorder.
    _unrecorded_attributes = frozenset({"robot_position", "attempts", "furniture"})

    def __init__(self, hass, entry, device):
        super().__init__()
        self.content_type = "image/png"  # after super(), which sets image/jpeg
        self.device_entry = device  # Xiaomi Home's own device
        self._entry = entry
        self._d = entry.data
        self._attr_unique_id = f"{entry.data['did']}_map"
        self._img: bytes | None = None
        self._drawn: MapImage | None = None  # the map that _img shows
        self._map: MapImage | None = None
        self._obj: str | None = None  # cloud object name
        self._map_due = 0.0  # monotonic deadline
        self._dev = self._sub = None  # xiaomi_home's MIoTDevice, and our subscription on it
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

    def _redact(self, text: str) -> str:
        """Text for an attribute or the log, which every HA user can read: short, without links
        (a signed one opens the map) and Mi account uids (object names: "<uid>/<did>/0")."""
        text = re.sub(r"(?i)https?(?::|%3A)\S+", "<url>", text[:1000].replace("\\/", "/"))
        text = re.sub(rf"[^/\s]+/(?={re.escape(self._d['did'])}/)", "<uid>/", text)
        if uid := self._d.get("uid"):
            text = text.replace(str(uid), "<uid>")
        return text[:300].encode("utf-8", "replace").decode()  # a lone surrogate breaks HA's JSON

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
        before = self._entry.options
        if not await self.hass.async_add_executor_job(self._mi.refresh):
            self._blocked = ("Mi session expired and could not be renewed: open Configure on "
                             "Xiaomi X20 Pro Map and log in again")
            raise RuntimeError(self._blocked)
        # Keep it over a restart: Xiaomi may have replaced the passToken.
        if self._entry.options is before:  # else the user has just logged in again: keep that
            self.hass.config_entries.async_update_entry(
                self._entry, options={**before, "session": self._mi.session()})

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
        if self.device_entry:
            self._vacuum = next((e.id for e in er.async_entries_for_device(
                er.async_get(self.hass), self.device_entry.id) if e.domain == "vacuum"), None)
        self._subscribe()
        self.async_on_remove(async_track_time_interval(self.hass, self._tick, TICK))
        # In the background: the first download must not hold up HA's startup.
        self._entry.async_create_background_task(self.hass, self._tick(), "x20 map first fetch")

    async def async_will_remove_from_hass(self) -> None:
        if self._dev:
            self._dev.unsub_property(*MAP_OBJ, self._sub)

    def _subscribe(self) -> None:
        """Hear about map uploads. Reloading xiaomi_home makes a new device object: follow it.
        MIoTDevice keeps a handler list, so this doesn't replace xiaomi_home's own subscriber."""
        devices = self.hass.data["xiaomi_home"]["devices"].get(self._d["xiaomi_home_entry_id"], [])
        dev = next((d for d in devices if d.did == self._d["did"]), None)
        if dev is not self._dev:
            self._dev = dev
            self._sub = dev and dev.sub_property(self._on_push, *MAP_OBJ)

    def _on_push(self, params: dict, _ctx) -> None:
        self.hass.loop.call_soon_threadsafe(self._uploaded, params.get("value"))

    @callback
    def _uploaded(self, raw) -> None:
        if name := object_name(raw):
            self._obj = name
            if "error" not in self._attr_extra_state_attributes:  # else keep the back-off
                self._map_due = 0

    async def _fetch_map(self) -> None:
        did, uid = self._d["did"], self._d["uid"]
        if self._obj is None:  # not pushed yet: ask
            try:
                res = await self._client().miot_http.get_props_async(
                    [{"did": did, "siid": MAP_OBJ[0], "piid": MAP_OBJ[1]}])
                self._obj = object_name((res or [{}])[0].get("value"))
            except Exception as ex:  # noqa: BLE001 - the guesses below usually work too
                _LOGGER.debug("map-obj-name not readable: %s", type(ex).__name__)
        # p10.1 first; then the "<uid>/<did>/<slot>" names xiaomi-vac guesses.
        names = list(dict.fromkeys(c for c in (self._obj, f"{uid}/{did}/0", f"{uid}/{did}/1") if c))
        url, name = await self._file_url(names)
        if not str(url).startswith("https://"):
            raise RuntimeError("map download refused: the link isn't https")
        try:
            async with async_get_clientsession(self.hass).get(
                    url, timeout=DOWNLOAD_TIMEOUT, allow_redirects=False) as r:  # could lead to http
                r.raise_for_status()
                raw = bytearray()
                async for chunk in r.content.iter_chunked(1 << 16):
                    raw += chunk
                    if len(raw) > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError("map file too large")
        except (aiohttp.ClientError, TimeoutError) as ex:  # str(ex) can carry the signed URL: keep it out
            status = getattr(ex, "status", "")
            raise RuntimeError(f"map download failed: {type(ex).__name__} {status}".rstrip()) from None
        self._map = await self.hass.async_add_executor_job(
            _parse_map, raw, self._d["model"], did)
        attrs = self._attr_extra_state_attributes
        attrs["obj_name_used"] = self._redact(name)
        if self._obj:
            attrs["map_obj_name"] = self._redact(self._obj)
        attrs["robot_position"] = (dict(zip(("x", "y", "yaw"), self._map.robot))
                                   if self._map.robot else None)
        # The type codes are still unknown (docs/research.md, open questions).
        attrs["furniture"] = self._map.furniture

    async def _tick(self, _now=None) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            self._subscribe()
            now = time.monotonic()
            vacuum = self._vacuum and er.async_resolve_entity_id(er.async_get(self.hass), self._vacuum)
            state = self.hass.states.get(vacuum) if vacuum else None
            active = bool(state and state.state in ACTIVE_STATES)
            changed = active != self._was_active
            if changed:
                self._map_due = min(self._map_due, now + MAP_REFRESH_ACTIVE_S)
            self._was_active = active
            self._attr_extra_state_attributes["live"] = active

            if now >= self._map_due:
                self._map_due = now + (MAP_REFRESH_ACTIVE_S if active else MAP_REFRESH_S)
                try:
                    await self._fetch_map()
                    self._attr_extra_state_attributes.pop("error", None)
                    self._attr_extra_state_attributes.pop("attempts", None)
                except Exception as ex:  # noqa: BLE001 - keep the last good map
                    err = self._redact(str(ex) or type(ex).__name__)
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
        # Encoded only when someone looks, and only if the map changed since.
        if (want := self._map) is not self._drawn:
            self._img = await self.hass.async_add_executor_job(want.png)
            self._drawn = want
        return self._img
