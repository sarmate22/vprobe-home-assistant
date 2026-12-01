"""Set up the Vprobe Home Assistant integration."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import VprobeConfigEntry, VprobeCoordinator

PLATFORMS = (Platform.SENSOR,)


async def async_setup_entry(hass: HomeAssistant, entry: VprobeConfigEntry) -> bool:
    """Load sensors for each configured probe."""
    coordinator = VprobeCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: VprobeConfigEntry) -> None:
    """Apply account, schedule and probe changes from the UI."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: VprobeConfigEntry) -> bool:
    """Unload the sensor platform and its polling listeners."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
