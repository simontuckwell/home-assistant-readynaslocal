"""Binary sensors for ReadyNAS integration."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
):
    """Set up ReadyNAS binary sensors using the shared coordinator."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    info = coordinator.device_info
    async_add_entities([
        ReadyNASHealthSensor(coordinator, entry, info),
        ReadyNASVolumeLowSpaceSensor(coordinator, entry, info),
        ReadyNASResilverInProgressSensor(coordinator, entry, info),
    ])


class ReadyNASVolumeLowSpaceSensor(CoordinatorEntity, BinarySensorEntity):
    """Binary sensor for ReadyNAS volume low space status."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry, device_info):
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{config_entry.entry_id}_volume_low_space"
        self._attr_name = "Volume Low Space"
        self._attr_device_info = DeviceInfo(**device_info) if device_info else None

    @property
    def is_on(self):
        """Return True if the volume space is low."""
        if not self.coordinator.data or "volumes" not in self.coordinator.data:
            return None

        # Get first volume's data
        if self.coordinator.data["volumes"]:
            volume = self.coordinator.data["volumes"][0]
            used_percentage = volume.get("used_percentage")
            # Preserve the existing first-volume, strictly above 90% policy.
            return used_percentage > 90 if used_percentage is not None else None

        return None

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        if not self.coordinator.data or "volumes" not in self.coordinator.data:
            return {}

        if self.coordinator.data["volumes"]:
            volume = self.coordinator.data["volumes"][0]
            used = volume.get("used_percentage")
            free = volume.get("free_gb")
            return {
                "used_percentage": round(used, 1) if used is not None else None,
                "free_gb": round(free, 2) if free is not None else None,
            }
        return {}


class ReadyNASResilverInProgressSensor(CoordinatorEntity, BinarySensorEntity):
    """Binary sensor for ReadyNAS resilver progress."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry, device_info):
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{config_entry.entry_id}_resilver_in_progress"
        self._attr_name = "Resilver In Progress"
        self._attr_device_info = DeviceInfo(**device_info) if device_info else None

    @property
    def is_on(self):
        """Return True if a resilver operation is currently running."""
        if not self.coordinator.data or "volumes" not in self.coordinator.data:
            return None

        for volume in self.coordinator.data["volumes"]:
            progress = volume.get("resilver_progress")
            time_remaining = volume.get("resilver_time_remaining_min")
            if progress is not None or time_remaining is not None:
                # Consider resilvering active when reported progress is between 0-100
                if progress is not None and 0 < progress < 100:
                    return True
                # Some firmware may only report time remaining
                if time_remaining is not None and time_remaining > 0:
                    return True
        return False

    @property
    def extra_state_attributes(self):
        """Return additional resilver attributes."""
        attributes = {}

        if not self.coordinator.data or "volumes" not in self.coordinator.data:
            return attributes

        resilver_volumes = []
        for volume in self.coordinator.data["volumes"]:
            progress = volume.get("resilver_progress")
            time_remaining = volume.get("resilver_time_remaining_min")
            if progress is not None or time_remaining is not None:
                resilver_volumes.append(
                    {
                        "name": volume.get("name"),
                        "resilver_progress": progress,
                        "resilver_time_remaining_min": time_remaining,
                    }
                )

        if resilver_volumes:
            attributes["volumes"] = resilver_volumes

        return attributes


class ReadyNASHealthSensor(CoordinatorEntity, BinarySensorEntity):
    """Binary sensor for ReadyNAS health status."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry, device_info):
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{config_entry.entry_id}_health_status"
        self._attr_name = "Health Status"
        self._attr_device_info = DeviceInfo(**device_info) if device_info else None

    @property
    def is_on(self):
        """Return True if the health status is degraded."""
        if not self.coordinator.data:
            return None
        health_status = self.coordinator.data.get("health")
        # Return True if health status is anything other than REDUNDANT
        return health_status != "REDUNDANT" if health_status else None

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        if not self.coordinator.data:
            return {}
        return {
            "health_status": self.coordinator.data.get("health", "unknown"),
        }
