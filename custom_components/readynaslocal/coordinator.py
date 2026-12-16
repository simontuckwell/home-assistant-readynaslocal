"""Shared polling coordinator for a single ReadyNAS."""

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .pyreadynas import ReadyNASAPI, ReadyNASAPIError
from .wol import CONF_WAKE_MAC_ADDRESSES, normalise_mac_addresses

_LOGGER = logging.getLogger(__name__)


class ReadyNASCoordinator(DataUpdateCoordinator):
    """Poll all platforms together without requiring a NAS at startup."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: ReadyNASAPI):
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"ReadyNAS {entry.data['host']}",
            update_interval=timedelta(seconds=30),
        )
        self.api = api
        self.data = {}
        self.last_update_success = False
        self.wake_mac_addresses = normalise_mac_addresses(
            entry.data.get(CONF_WAKE_MAC_ADDRESSES)
        )

    async def _async_update_data(self):
        """Fetch a single snapshot for every entity on this NAS."""
        try:
            data = await self.api.get_health_info()
            if not data:
                raise UpdateFailed("Empty response from ReadyNAS")
            data["volumes"] = data.get("volumes") or []
            data["health"] = (
                data["volumes"][0].get("health", "unknown")
                if data["volumes"] else None
            )
            # Persist identity before the optional fan request: a slow fan
            # endpoint must not prevent learning a valid MAC address.
            self._remember_mac_addresses(data)
            fan_mode = await self.api.get_fan_mode()
            data["fan_mode"] = None if fan_mode == "unknown" else fan_mode
            return data
        except ReadyNASAPIError as err:
            raise UpdateFailed(str(err)) from err

    def _remember_mac_addresses(self, data):
        """Remember the last valid interface list across restarts.

        Config entry data owns the device identity; update only on change.
        Missing/invalid responses must never erase the known wake targets.
        """
        addresses = normalise_mac_addresses(
            (data.get("os_data") or {}).get("mac_address")
        )
        if not addresses or addresses == self.wake_mac_addresses:
            return
        entry = self.config_entry
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WAKE_MAC_ADDRESSES: list(addresses)}
        )
        self.wake_mac_addresses = addresses

    @property
    def device_info(self):
        """Keep the existing device identifier and only report known metadata."""
        host = self.config_entry.data["host"]
        info = {
            "identifiers": {(DOMAIN, f"readynas_{host}")},
            "name": f"ReadyNAS ({host})",
            "manufacturer": "NETGEAR",
        }
        os_data = self.data.get("os_data") or {}
        for key, source in (
            ("model", "model"),
            ("sw_version", "firmware_version"),
            ("serial_number", "serial_number"),
        ):
            value = os_data.get(source)
            if value and value != "Unknown":
                info[key] = value
        return info
