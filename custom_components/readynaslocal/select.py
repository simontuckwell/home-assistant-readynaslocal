"""Select entities for ReadyNAS integration."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .pyreadynas import ReadyNASAPIError

async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
):
    """Set up the fan select using the shared coordinator."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ReadyNASFanMode(coordinator, entry, coordinator.api, coordinator.device_info)
    ])


class ReadyNASFanMode(CoordinatorEntity, SelectEntity):
    """Select entity for fan mode control."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = ["cool", "balanced", "quiet"]
    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, api, device_info=None):
        """Initialize the fan mode select."""
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._api = api
        self._attr_unique_id = f"{config_entry.entry_id}_fan_mode"
        self._attr_name = "Fan Mode"
        self._attr_device_info = DeviceInfo(**device_info) if device_info else None

    @property
    def available(self):
        """Only offer fan control when the NAS reports a supported mode."""
        return super().available and self.current_option in self.options

    @property
    def current_option(self) -> str | None:
        """Return the current fan mode."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get("fan_mode")

    async def async_select_option(self, option: str) -> None:
        """Change the fan mode."""
        try:
            await self._api.set_fan_mode(option)
        except ReadyNASAPIError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
