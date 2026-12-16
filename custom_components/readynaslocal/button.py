"""Button for ReadyNAS integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .pyreadynas import ReadyNASAPIError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ReadyNAS button based on a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ReadyNASShutdownButton(coordinator, entry)])


class ReadyNASShutdownButton(CoordinatorEntity, ButtonEntity):
    """Representation of ReadyNAS shutdown button."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._api = coordinator.api
        self._attr_name = "Shutdown"
        self._attr_unique_id = f"readynas_{entry.data['host']}_shutdown"
        self.icon = "mdi:power"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Handle the button press."""
        try:
            await self._api.shutdown_nas()
        except ReadyNASAPIError as err:
            raise HomeAssistantError(str(err)) from err
