"""Button for ReadyNAS integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ReadyNAS button based on a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ReadyNASShutdownButton(coordinator, entry),
        ReadyNASWakeButton(coordinator, entry),
    ])


class ReadyNASShutdownButton(CoordinatorEntity, ButtonEntity):
    """Representation of ReadyNAS shutdown button."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._attr_name = "Shutdown"
        self._attr_unique_id = f"readynas_{entry.data['host']}_shutdown"
        self._attr_icon = "mdi:power-off"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        """Handle the button press."""
        await self.coordinator.async_power_off()


class ReadyNASWakeButton(CoordinatorEntity, ButtonEntity):
    """Wake a NAS using the last known network interface addresses."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_has_entity_name = True
    _attr_name = "Wake on LAN"
    _attr_icon = "mdi:power-on"

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"readynas_{entry.data['host']}_wake_on_lan"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        """Wake must remain possible even when regular polling fails."""
        return bool(self.coordinator.wake_mac_addresses)

    async def async_press(self) -> None:
        """Send a magic packet to every known valid interface."""
        await self.coordinator.async_power_on()
