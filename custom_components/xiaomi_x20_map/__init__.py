"""Live map camera for Xiaomi vacuums, riding on the xiaomi_home integration's cloud session."""
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

DOMAIN = "xiaomi_x20_map"
PLATFORMS = ["camera"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.data["xiaomi_home_entry_id"] not in hass.data.get("xiaomi_home", {}).get("miot_clients", {}):
        raise ConfigEntryNotReady("Xiaomi Home isn't running yet (or was removed and re-added: "
                                  "then remove and re-add this integration too)")
    if "password" in entry.options:  # saved by <= 0.3.3, never needed
        hass.config_entries.async_update_entry(
            entry, options={k: v for k, v in entry.options.items() if k != "password"})
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
