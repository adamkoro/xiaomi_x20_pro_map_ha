"""The integration inside a real Home Assistant core, with xiaomi_home and Xiaomi's cloud faked.

Run: uv run --no-project --with pytest-homeassistant-custom-component --with PyTurboJPEG
     python -m pytest --asyncio-mode=auto tests/test_ha.py
"""
import base64
import json
import os
import pathlib
import re
import shutil
import sys
import time
import zlib
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import HANDLERS, ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_fire_time_changed,
    mock_integration,
)

import custom_components
from custom_components.xiaomi_x20_map.map import _aes, map_key, padding
from custom_components.xiaomi_x20_map.micloud import LoginError

DID, MODEL = "123456789", "xiaomi.vacuum.d102gl"
SESSION = {"user_id": "42", "ssecurity": "old", "service_token": "old", "pass_token": "pt"}
URL = "https://fds.example/map?sig=secret"


def _blob() -> bytes:
    data = {"width": 4, "height": 4, "resolution": 50, "position": {"x": 50, "y": 100, "yaw": 7854},
            "map_data": base64.b64encode(zlib.compress(b"\1" * 16)).decode()}
    p = padding.PKCS7(128).padder()
    plain = p.update(zlib.compress(json.dumps(data).encode())) + p.finalize()
    return json.dumps({"version": 2, "data": base64.b64encode(
        _aes(map_key(MODEL, DID), plain, True)).decode()}).encode()


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let hass load custom_components/."""


@pytest.fixture
def mock_bluetooth_adapters():
    """Replaces the plugin's own fixture: no Bluetooth here, and it breaks on habluetooth updates."""


class Robot:
    """xiaomi_home's MIoTDevice: push subscriptions only."""
    did = DID

    def __init__(self):
        self.subs = {}

    def sub_property(self, handler, siid, piid):
        self.subs[siid, piid] = handler
        return 1

    def unsub_property(self, siid, piid, sub_id):
        del self.subs[siid, piid]

    def uploaded(self, index):
        """What d102gl pushes after every map upload, about every 10 s while it cleans."""
        self.subs[10, 1]({"value": json.dumps({"index": index, "obj_name": f"42/{DID}/0"})}, None)


@pytest.fixture
def env(hass, aioclient_mock):
    mock_integration(hass, MockModule("xiaomi_home"))
    xh = MockConfigEntry(domain="xiaomi_home")
    xh.add_to_hass(hass)
    vac = dr.async_get(hass).async_get_or_create(
        config_entry_id=xh.entry_id, identifiers={("xiaomi_home", f"de_{DID}")}, name="Robi")
    http = SimpleNamespace(get_props_async=AsyncMock(return_value=[
        {"piid": 1, "value": f"42/{DID}/0", "code": 0}]))
    client = SimpleNamespace(cloud_server="de", miot_http=http, device_list={})
    robot = Robot()
    hass.data["xiaomi_home"] = {"miot_clients": {xh.entry_id: client}, "devices": {xh.entry_id: [robot]}}
    entry = MockConfigEntry(
        domain="xiaomi_x20_map", unique_id=DID, options={"username": "u", "session": SESSION},
        data={"xiaomi_home_entry_id": xh.entry_id, "did": DID, "model": MODEL, "uid": "42"})
    entry.add_to_hass(hass)
    aioclient_mock.get(URL, content=_blob())
    return SimpleNamespace(entry=entry, vac=vac, robot=robot, xh=xh)


async def _setup(hass, env, call):
    def refresh(mi):
        mi._token, mi._pass_token = "new", "pt2"
        return True

    with patch("custom_components.xiaomi_x20_map.micloud.MiCloud.call", call), \
            patch("custom_components.xiaomi_x20_map.micloud.MiCloud.refresh", refresh):
        await hass.config_entries.async_setup(env.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


def _cam(hass) -> str:
    return er.async_get(hass).async_get_entity_id("camera", "xiaomi_x20_map", f"{DID}_map")


def _ok(mi, server, path, data):
    return 200, {"result": {"url": URL}}


async def test_png_on_the_xiaomi_home_device(hass, env, caplog):
    # What an older version left behind: a device of our own that copies xiaomi_home's identifier.
    reg = dr.async_get(hass)
    old = reg.async_get_or_create(config_entry_id=env.entry.entry_id,
                                  identifiers={("xiaomi_home", f"de_{DID}")})
    er.async_get(hass).async_get_or_create("camera", "xiaomi_x20_map", f"{DID}_map", device_id=old.id,
                                           config_entry=env.entry, suggested_object_id="robi_map")
    await _setup(hass, env, _ok)
    img = await async_get_image(hass, _cam(hass))
    assert img.content.startswith(b"\x89PNG") and img.content_type == "image/png"
    assert er.async_get(hass).async_get(_cam(hass)).device_id == env.vac.id
    assert not dr.async_entries_for_config_entry(reg, env.entry.entry_id)
    assert "deprecated" not in caplog.text


async def test_hungarian(hass, env):
    def shape(v):  # same keys, same {placeholders}
        return {k: shape(x) for k, x in v.items()} if isinstance(v, dict) else sorted(re.findall(r"{\w+}", v))

    folder = pathlib.Path(__file__).parents[1] / "custom_components/xiaomi_x20_map/translations"
    en, hu = (json.loads((folder / f"{lang}.json").read_text("utf-8")) for lang in ("en", "hu"))
    assert shape(en) == shape(hu)
    hass.config.language = "hu"
    await _setup(hass, env, _ok)
    assert hass.states.get(_cam(hass)).name == "Robi Térkép"


async def test_waits_for_xiaomi_home(hass, env):
    hass.data["xiaomi_home"]["miot_clients"].clear()
    await _setup(hass, env, _ok)
    assert env.entry.state is ConfigEntryState.SETUP_RETRY


async def test_expired_session_is_renewed_at_once_and_saved(hass, env):
    def call(mi, server, path, data):
        return _ok(mi, server, path, data) if mi._token == "new" else (401, "auth err")

    await _setup(hass, env, call)
    assert "error" not in hass.states.get(_cam(hass)).attributes
    assert env.entry.options["session"]["pass_token"] == "pt2"
    assert env.entry.state is ConfigEntryState.LOADED


async def test_odd_answer_from_one_route_does_not_stop_the_others(hass, env):
    def call(mi, server, path, data):
        return _ok(mi, server, path, data) if path.endswith("_pro") else (200, {"result": "fail"})

    await _setup(hass, env, call)
    assert "error" not in hass.states.get(_cam(hass)).attributes


async def test_download_timeout_has_a_message(hass, env, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, exc=TimeoutError())
    await _setup(hass, env, _ok)
    error = hass.states.get(_cam(hass)).attributes["error"]
    assert "TimeoutError" in error and "secret" not in error


async def test_oversized_or_plain_http_download_is_refused(hass, env, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, content=b"0" * (4 * 2**20 + 1))
    await _setup(hass, env, _ok)
    assert "too large" in hass.states.get(_cam(hass)).attributes["error"]
    await hass.config_entries.async_unload(env.entry.entry_id)
    asked = aioclient_mock.call_count
    await _setup(hass, env, lambda *_: (200, {"result": {"url": URL.replace("https", "http")}}))
    error = hass.states.get(_cam(hass)).attributes["error"]
    assert "https" in error and "secret" not in error and aioclient_mock.call_count == asked


async def test_attributes_hold_no_secret_and_no_junk(hass, env):
    # Another account's map (shared home), a link in Xiaomi's text, and text JSON can't carry.
    client = hass.data["xiaomi_home"]["miot_clients"][env.xh.entry_id]
    client.miot_http.get_props_async.return_value = [{"value": f"777777/{DID}/0"}]
    text = f"\ud800 888888\\/{DID}\\/0 HTTPS:\\/\\/fds.example/map?sig=secret " + "x" * 10**6
    await _setup(hass, env, lambda *_: (200, {"code": 1, "message": text}))
    attempts = hass.states.get(_cam(hass)).attributes["attempts"]
    assert f"<uid>/{DID}/0" in attempts[0]
    assert not re.search("777777|888888|secret", str(attempts)) and len(str(attempts)) < 5000
    "".join(attempts).encode()


async def test_renewal_does_not_overwrite_a_newer_login(hass, env):
    def refresh(mi):  # the user logs in again while this runs
        hass.loop.call_soon_threadsafe(lambda: hass.config_entries.async_update_entry(
            env.entry, options={"username": "u", "session": {"n": 1}}))
        time.sleep(0.05)
        return True

    hass.config_entries.async_update_entry(
        env.entry, options={"username": "u", "session": {**SESSION, "service_token": None}})
    with patch("custom_components.xiaomi_x20_map.micloud.MiCloud.call", _ok), \
            patch("custom_components.xiaomi_x20_map.micloud.MiCloud.refresh", refresh):
        await hass.config_entries.async_setup(env.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert env.entry.options["session"] == {"n": 1}


async def test_every_upload_is_fetched_once(hass, env):
    asked = []

    def call(mi, server, path, data):
        asked.append(data["obj_name"])
        return _ok(mi, server, path, data)

    async def tick():
        nonlocal now
        now += timedelta(seconds=3)
        await hass.async_block_till_done()  # let the push arrive first
        async_fire_time_changed(hass, now)
        await hass.async_block_till_done(wait_background_tasks=True)

    now = dt_util.utcnow()
    await _setup(hass, env, call)
    with patch("custom_components.xiaomi_x20_map.micloud.MiCloud.call", call):
        await tick()
        assert asked == [f"42/{DID}/0"]  # nothing new: no download
        env.robot.uploaded(1798033997)
        await tick()
        assert len(asked) == 2
        await tick()
        assert asked == [f"42/{DID}/0"] * 2  # the name inside the JSON, not the JSON itself
        # Reloading xiaomi_home makes new device objects: subscribe to those.
        env.robot = Robot()
        hass.data["xiaomi_home"]["devices"][env.xh.entry_id] = [env.robot]
        await tick()
        env.robot.uploaded(1798034009)
        await tick()
    assert len(asked) == 3
    attrs = hass.states.get(_cam(hass)).attributes
    assert attrs["map_obj_name"] == f"<uid>/{DID}/0"
    assert attrs["robot_position"] == {"x": 50, "y": 100, "yaw": 90}
    assert await hass.config_entries.async_unload(env.entry.entry_id)
    assert not env.robot.subs


async def test_new_login_reloads(hass, env):
    await _setup(hass, env, _ok)
    flow = await hass.config_entries.options.async_init(env.entry.entry_id)
    with patch("custom_components.xiaomi_x20_map.config_flow.MiCloud.begin_login", lambda mi: "ok"), \
            patch("custom_components.xiaomi_x20_map.config_flow.MiCloud.session", lambda mi: {"n": 1}), \
            patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await hass.config_entries.options.async_configure(
            flow["flow_id"], {"username": "u", "password": "p"})
        await hass.async_block_till_done()
    assert env.entry.options == {"username": "u", "session": {"n": 1}}
    reload.assert_awaited_once_with(env.entry.entry_id)


async def test_login_refusal_shows_no_links(hass, env):
    def refuse(mi):
        raise LoginError("Xiaomi refused the login (code ![p](https://evil.example/p.png): www.evil.example <b>)")

    await _setup(hass, env, _ok)
    flow = await hass.config_entries.options.async_init(env.entry.entry_id)
    with patch("custom_components.xiaomi_x20_map.config_flow.MiCloud.begin_login", refuse):
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"username": "u", "password": "p"})
    assert flow["errors"] == {"base": "invalid_auth"}
    info = flow["description_placeholders"]["info"]
    assert info.startswith("**Xiaomi refused the login") and not set("[]!<>/.") & set(info)


async def test_update_without_restart(hass, env, tmp_path, monkeypatch):
    """New files on disk are picked up by themselves; a broken update recovers once it's fixed."""
    pkg = tmp_path / "xiaomi_x20_map"
    shutil.copytree(pathlib.Path(__file__).parents[1] / "custom_components/xiaomi_x20_map", pkg,
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in [n for n in sys.modules if n.startswith("custom_components.xiaomi_x20_map")]:
        monkeypatch.delitem(sys.modules, name)  # and put the real ones back afterwards
    monkeypatch.delitem(HANDLERS, "xiaomi_x20_map", raising=False)
    monkeypatch.setattr(custom_components, "xiaomi_x20_map", None, raising=False)
    monkeypatch.setattr(custom_components, "__path__", [str(tmp_path)])
    hass.config_entries.async_update_entry(env.entry, options={})  # no Mi session: no network

    clock = time.time()

    def change(name, old, new):
        nonlocal clock
        clock += 10
        text = (pkg / name).read_text("utf-8")
        assert old in text
        (pkg / name).write_text(text.replace(old, new), "utf-8")
        os.utime(pkg / name, (clock, clock))

    async def ticks(n):
        for _ in range(n):
            later.append(later[-1] + timedelta(seconds=31))
            async_fire_time_changed(hass, later[-1])
            await hass.async_block_till_done(wait_background_tasks=True)

    later = [dt_util.utcnow()]
    await hass.config_entries.async_setup(env.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    def running():
        cam = sys.modules["custom_components.xiaomi_x20_map.camera"]
        entity = hass.data["camera"].get_entity(_cam(hass))
        return (entity.frame_interval, cam.MapImage._marker.__globals__["ROBOT_RADIUS_MM"],
                hass.states.get(_cam(hass)).attributes["version"])

    version = running()[2]
    assert running() == (2, 175, version)
    change("camera.py", "_attr_frame_interval = 2", "_attr_frame_interval = 7")
    change("map.py", "ROBOT_RADIUS_MM = 175", "ROBOT_RADIUS_MM = 180")
    change("manifest.json", f'"version": "{version}"', '"version": "99.0.0"')
    for owner in ("xiaomi_x20_map", "other"):  # what HACS does after every update
        ir.async_create_issue(hass, "hacs", f"restart_required_1_{owner}", is_fixable=True, issue_domain=owner,
                              severity=ir.IssueSeverity.WARNING, translation_key="restart_required")
    await ticks(1)
    assert len(ir.async_get(hass).issues) == 2
    assert running() == (2, 175, version)  # maybe still being copied: wait for the next check
    await ticks(1)
    assert running() == (7, 180, "99.0.0")
    assert list(ir.async_get(hass).issues) == [("hacs", "restart_required_1_other")]  # only ours is settled
    flows = sys.modules["custom_components.xiaomi_x20_map.config_flow"]
    assert HANDLERS["xiaomi_x20_map"] is flows.XiaomiX20MapFlow  # Configure uses the new code too
    assert env.entry.state is ConfigEntryState.LOADED

    change("map.py", "import math", "import math, not_installed")
    await ticks(2)
    assert env.entry.state is ConfigEntryState.SETUP_RETRY and "restart" in env.entry.reason
    change("map.py", "import math, not_installed", "import math")
    await hass.config_entries.async_reload(env.entry.entry_id)
    assert env.entry.state is ConfigEntryState.LOADED
