"""Live map camera for Xiaomi vacuums, riding on the xiaomi_home integration's cloud session.

Updates without a Home Assistant restart: HA imports an integration's code only once, so this
module watches its own files, and when an update replaced them it imports them again and
reloads only this integration's config entries. See docs/architecture.md, "Hot update".
"""
import importlib
import json
import logging
import sys
from datetime import timedelta
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import translation
from homeassistant.helpers.event import async_track_time_interval

_LOGGER = logging.getLogger(__name__)
DOMAIN = "xiaomi_x20_map"
PLATFORMS = ["camera"]
UPDATE_CHECK = timedelta(seconds=30)
_DIR = Path(__file__).parent


def _stamp() -> dict[str, tuple[int, int]]:
    """Mtime and size of our files; {} while an update is replacing them. Blocking."""
    try:
        return {p.name: (s.st_mtime_ns, s.st_size) for p in _DIR.glob("*.*") for s in [p.stat()]}
    except OSError:
        return {}


_LOADED = _stamp()  # the files this code was imported from
VERSION = json.loads((_DIR / "manifest.json").read_text("utf-8"))["version"]


def _load_new_code() -> bool:
    """Import our files again if they changed. True if they did. Blocking."""
    global _LOADED
    if _stamp() in ({}, _LOADED):
        return False
    # HA keeps references to these modules, so they are reloaded in place (this one first:
    # the others import from it). The rest is dropped and gets imported afresh by them.
    for name in [n for n in sys.modules if n.startswith(f"{__name__}.")]:
        if name.rpartition(".")[2] not in ("config_flow", *PLATFORMS):
            del sys.modules[name]
    importlib.invalidate_caches()
    try:
        importlib.reload(sys.modules[__name__])
        for name in ("config_flow", *PLATFORMS):
            if module := sys.modules.get(f"{__name__}.{name}"):
                importlib.reload(module)
    except Exception:
        _LOADED = None  # try again at the next setup
        raise
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        updated = await hass.async_add_import_executor_job(_load_new_code)
    except Exception as ex:
        raise ConfigEntryNotReady(
            f"The installed update can't be loaded on the fly, restart Home Assistant: {ex!r}") from ex
    if updated:
        _LOGGER.info("Loaded version %s without a restart", VERSION)
        if invalidate := getattr(translation, "async_invalidate_translations", None):  # HA 2026.11+
            invalidate(hass, {DOMAIN})
        return await async_setup_entry(hass, entry)  # the new one: the reload replaced it

    if entry.data["xiaomi_home_entry_id"] not in hass.data.get("xiaomi_home", {}).get("miot_clients", {}):
        raise ConfigEntryNotReady("Xiaomi Home isn't running yet (or was removed and re-added: "
                                  "then remove and re-add this integration too)")
    if "password" in entry.options:  # saved by <= 0.3.3, never needed
        hass.config_entries.async_update_entry(
            entry, options={k: v for k, v in entry.options.items() if k != "password"})
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # HACS asks for a restart after every update of any integration. The new code runs by now.
    for domain, issue_id in [key for key, issue in ir.async_get(hass).issues.items()
                             if issue.issue_domain == DOMAIN and key[1].startswith("restart_required")]:
        ir.async_delete_issue(hass, domain, issue_id)

    loaded = seen = _LOADED

    async def _check_for_update(_now) -> None:
        nonlocal seen
        stamp = await hass.async_add_executor_job(_stamp)
        if stamp and stamp != loaded and stamp == seen:  # changed, and no longer changing
            hass.config_entries.async_schedule_reload(entry.entry_id)
        seen = stamp

    entry.async_on_unload(async_track_time_interval(hass, _check_for_update, UPDATE_CHECK))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
