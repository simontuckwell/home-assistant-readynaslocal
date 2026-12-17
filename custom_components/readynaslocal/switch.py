"""Combined power switch for ReadyNAS."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
):
    """Add the primary power control without additional polling."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ReadyNASPowerSwitch(coordinator, entry)])


class ReadyNASPowerSwitch(CoordinatorEntity, SwitchEntity):
    """Expose observed NAS power state and deterministic on/off actions."""

    _attr_has_entity_name = True
    _attr_name = "Power"
    _attr_icon = "mdi:power"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = f"readynas_{entry.data['host']}_power"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool | None:
        """Return the inferred power state; never assume a command succeeded."""
        return self.coordinator.power_state

    @property
    def available(self) -> bool:
        """Allow waking offline NAS units with known MAC addresses."""
        return bool(self.coordinator.wake_mac_addresses) or self.is_on is True

    async def async_turn_on(self, **kwargs):
        """Wake only if not already observed on."""
        if self.is_on is not True:
            await self.coordinator.async_power_on()

    async def async_turn_off(self, **kwargs):
        """Shut down only if observed on; an unknown state is not a safe off."""
        if self.is_on is False:
            return
        if self.is_on is None:
            raise HomeAssistantError(
                "ReadyNAS power state is unknown; wait for monitoring to recover"
            )
        if not self.coordinator.last_update_success:
            raise HomeAssistantError(
                "ReadyNAS is reachable but its management API is not ready"
            )
        await self.coordinator.async_power_off()
