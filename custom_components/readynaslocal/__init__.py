"""Module for ReadyNAS integration with Home Assistant."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SSL, Platform
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .coordinator import ReadyNASCoordinator
from .dashboard import async_register_card
from .pyreadynas import ReadyNASAPI

PLATFORMS = [Platform.BUTTON, Platform.BINARY_SENSOR, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the optional dashboard module once, not once per NAS."""
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    """Set up the entry without waiting for a network response."""
    api = ReadyNASAPI(
        entry.data["host"],
        entry.data["username"],
        entry.data["password"],
        use_ssl=entry.data.get("use_ssl", entry.data.get(CONF_SSL, True)),
        ignore_ssl_errors=entry.data.get("ignore_ssl_errors", True),
    )
    coordinator = ReadyNASCoordinator(hass, entry, api)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    @callback
    def remove_coordinator() -> None:
        """Remove runtime data without returning a coroutine or object."""
        hass.data[DOMAIN].pop(entry.entry_id, None)

    entry.async_on_unload(remove_coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # The entry owns this task, so it is cancelled on unload or shutdown.
    # Failure is handled by the coordinator, not by platform setup.
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), f"ReadyNAS {entry.entry_id} initial refresh"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload all platforms; entry callbacks stop polling and remove runtime data."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
