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
        addresses = self.coordinator.wake_mac_addresses
        if not addresses:
            raise HomeAssistantError("No known MAC address; connect the NAS first")
        failures = []
        for mac in addresses:
            try:
                await self.hass.services.async_call(
                    "wake_on_lan",
                    "send_magic_packet",
                    {"mac": mac},
                    blocking=True,
                )
            except (HomeAssistantError, OSError) as err:
                failures.append(err)
        if len(failures) == len(addresses):
            raise HomeAssistantError("Could not send Wake-on-LAN packets") from failures[0]
