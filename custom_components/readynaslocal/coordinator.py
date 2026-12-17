"""Shared polling coordinator for a single ReadyNAS."""

from datetime import timedelta
import logging
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .pyreadynas import ReadyNASAPI, ReadyNASAPIError
from .wol import CONF_WAKE_MAC_ADDRESSES, normalise_mac_addresses
from .reachability import async_probe_host

_LOGGER = logging.getLogger(__name__)
OFFLINE_GRACE_SECONDS = 60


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
        self.power_state: bool | None = None
        self._published_power_state: bool | None = None
        self._first_connection_failure: float | None = None
        self._connection_failures = 0
        self._last_failure_was_connection = False
        self.wake_mac_addresses = normalise_mac_addresses(
            entry.data.get(CONF_WAKE_MAC_ADDRESSES)
        )

    async def _async_update_data(self):
        """Fetch a snapshot and infer power from existing API traffic."""
        try:
            data = await self.api.get_health_info()
            if not data:
                self._reset_connection_failures()
                self.power_state = None
                raise UpdateFailed("Empty response from ReadyNAS")
        except ReadyNASAPIError as err:
            await self._async_record_power_failure(err)
            raise UpdateFailed(str(err)) from err

        # A successful health response proves the NAS is up, even if the
        # optional fan request fails subsequently.
        self._reset_connection_failures()
        self.power_state = True
        self._last_failure_was_connection = False
        data["volumes"] = data.get("volumes") or []
        data["health"] = (
            data["volumes"][0].get("health", "unknown")
            if data["volumes"] else None
        )
        self._remember_mac_addresses(data)
        try:
            fan_mode = await self.api.get_fan_mode()
        except ReadyNASAPIError as err:
            raise UpdateFailed(str(err)) from err
        data["fan_mode"] = None if fan_mode == "unknown" else fan_mode
        return data

    def _reset_connection_failures(self):
        self._first_connection_failure = None
        self._connection_failures = 0

    async def _async_record_power_failure(self, err: ReadyNASAPIError):
        """Use a lightweight ping when API polling cannot establish power."""
        if not err.retry_backoff:
            self._last_failure_was_connection = err.connection_failure

        reachable = await async_probe_host(self.config_entry.data["host"])
        if reachable is True:
            self._reset_connection_failures()
            self.power_state = True
            return
        if reachable is None or not self._last_failure_was_connection:
            # DNS, permission, authentication and protocol errors are not
            # reliable evidence of power-off.
            self._reset_connection_failures()
            self.power_state = None
            return

        # Even during API backoff a missed ping is a real observation.
        now = monotonic()
        if self._first_connection_failure is None:
            self._first_connection_failure = now
        self._connection_failures += 1
        if (
            self._connection_failures >= 2
            and now - self._first_connection_failure >= OFFLINE_GRACE_SECONDS
        ):
            self.power_state = False

    @callback
    def _async_refresh_finished(self):
        """Notify listeners even when consecutive failed polls change power."""
        super()._async_refresh_finished()
        changed = self.power_state != self._published_power_state
        self._published_power_state = self.power_state
        if changed and not self.last_update_success:
            self.async_update_listeners()

    async def async_power_on(self):
        """Send wake packets independently of the management API."""
        addresses = self.wake_mac_addresses
        if not addresses:
            raise HomeAssistantError("No known MAC address; connect the NAS first")
        failures = []
        for mac in addresses:
            try:
                await self.hass.services.async_call(
                    "wake_on_lan", "send_magic_packet", {"mac": mac}, blocking=True
                )
            except (HomeAssistantError, OSError) as err:
                failures.append(err)
        if len(failures) == len(addresses):
            raise HomeAssistantError("Could not send Wake-on-LAN packets") from failures[0]

    async def async_power_off(self):
        """Request a graceful shutdown without changing the observed state."""
        try:
            await self.api.shutdown_nas()
        except ReadyNASAPIError as err:
            raise HomeAssistantError(str(err)) from err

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
