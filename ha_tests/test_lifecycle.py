"""Test offline setup, automatic recovery and entity identity in Home Assistant."""

import asyncio

import pytest
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.readynaslocal.const import DOMAIN
from custom_components.readynaslocal.pyreadynas import ReadyNASAPIError
from custom_components.readynaslocal.wol import CONF_WAKE_MAC_ADDRESSES


@pytest.fixture(autouse=True)
def probe():
    """Never send actual ICMP traffic in lifecycle tests."""
    with patch("custom_components.readynaslocal.coordinator.async_probe_host", new_callable=AsyncMock, return_value=False) as mock:
        yield mock


def snapshot(disks=1):
    return {
        "cpu_temp": 42,
        "fan_speed": 1000,
        "disks": [
            {"model": "Test disk", "temperature": 30, "status": "ONLINE",
             "capacity": 1000000000} for _ in range(disks)
        ],
        "volumes": [{
            "name": "data", "health": "REDUNDANT", "capacity_gb": 100,
            "free_gb": 50, "used_gb": 50, "used_percentage": 50,
            "raid_level": "RAID 1", "encryption_enabled": False,
            "auto_expand": False, "quota_enabled": False, "raid_configs": [],
        }],
        "os_data": {"model": "ReadyNAS 104", "mac_address": "00:11:22:33:44:55",
                    "firmware_version": "6.10.10", "uptime": "3600"},
    }


async def test_offline_setup_and_recovery(hass):
    """Setup must not wait for the NAS, and discovery must survive failure."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="ReadyNAS Test",
        data={"host": "nas.test", "username": "admin", "password": "test"},
    )
    entry.add_to_hass(hass)
    started = asyncio.Event()
    release = asyncio.Event()

    async def offline():
        started.set()
        await release.wait()
        raise ReadyNASAPIError("offline")

    with patch("custom_components.readynaslocal.ReadyNASAPI") as api_class:
        api = api_class.return_value
        api.get_health_info = AsyncMock(side_effect=offline)
        api.get_fan_mode = AsyncMock(return_value="balanced")
        try:
            assert await asyncio.wait_for(
                hass.config_entries.async_setup(entry.entry_id), timeout=5
            )
            assert entry.state is ConfigEntryState.LOADED
            await asyncio.wait_for(started.wait(), timeout=5)
            coordinator = hass.data[DOMAIN][entry.entry_id]
            assert coordinator.last_update_success is False
            await hass.async_block_till_done()
            registry = er.async_get(hass)
            cpu = registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_cpu_temp"
            )
            shutdown = registry.async_get_entity_id(
                "button", DOMAIN, "readynas_nas.test_shutdown"
            )
            wake = registry.async_get_entity_id(
                "button", DOMAIN, "readynas_nas.test_wake_on_lan"
            )
            assert wake
            assert hass.states.get(wake).state == "unavailable"
            assert cpu and shutdown
            assert hass.states.get(cpu).state == "unavailable"
            assert hass.states.get(shutdown).state == "unavailable"
            release.set()
            # Join the initial refresh via the mock's completion and event loop.
            for _ in range(20):
                await asyncio.sleep(0)
                if coordinator.last_exception is not None:
                    break
            assert isinstance(coordinator.last_exception, Exception)
            assert api.get_fan_mode.await_count == 0

            api.get_health_info.side_effect = None
            api.get_health_info.return_value = snapshot()
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert coordinator.last_update_success
            assert hass.states.get(cpu).state == "42"
            assert hass.states.get(shutdown).state != "unavailable"
            assert api.get_health_info.await_count == 2
            assert api.get_fan_mode.await_count == 1
            disk = registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_disk_0"
            )
            volume = registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_volume_data"
            )
            mac = registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_mac_address_1"
            )
            fan = registry.async_get_entity_id(
                "select", DOMAIN, f"{entry.entry_id}_fan_mode"
            )
            assert disk and volume and mac and fan
            assert hass.states.get(disk).state == "ONLINE"
            assert hass.states.get(fan).state == "balanced"

            api.get_health_info.side_effect = ReadyNASAPIError("offline again")
            await coordinator.async_refresh()
            assert hass.states.get(cpu).state == "unavailable"
            assert hass.states.get(disk).state == "unavailable"
            assert hass.states.get(wake).state != "unavailable"
            assert hass.states.get(shutdown).state == "unavailable"

            api.get_health_info.side_effect = None
            api.get_health_info.return_value = snapshot(disks=2)
            await coordinator.async_refresh()
            await hass.async_block_till_done()
            assert hass.states.get(disk).state == "ONLINE"
            assert registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_disk_0"
            ) == disk
            assert registry.async_get_entity_id(
                "sensor", DOMAIN, "readynas_nas.test_disk_1"
            )
            assert await hass.config_entries.async_unload(entry.entry_id)
            assert entry.entry_id not in hass.data[DOMAIN]
        finally:
            release.set()


async def test_wake_on_lan_persists_across_reload(hass):
    """Wake an offline NAS after rediscovering and persisting its interfaces."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="ReadyNAS Wake Test",
        data={"host": "wake.test", "username": "admin", "password": "test"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.readynaslocal.ReadyNASAPI") as api_class:
        api = api_class.return_value
        data = snapshot()
        data["os_data"]["mac_address"] = (
            "00:11:22:33:44:55, 02-AA-BB-CC-DD-EE, "
            "001122334455, Unknown, FF:FF:FF:FF:FF:FF"
        )
        api.get_health_info = AsyncMock(return_value=data)
        api.get_fan_mode = AsyncMock(return_value="balanced")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]
        # Background refresh may already have completed; wait for the result.
        for _ in range(20):
            if coordinator.last_update_success:
                break
            await asyncio.sleep(0)
        await hass.async_block_till_done()
        expected = ["00:11:22:33:44:55", "02:aa:bb:cc:dd:ee"]
        assert entry.data[CONF_WAKE_MAC_ADDRESSES] == expected
        assert entry.data["host"] == "wake.test"
        assert entry.data["password"] == "test"

        registry = er.async_get(hass)
        wake = registry.async_get_entity_id(
            "button", DOMAIN, "readynas_wake.test_wake_on_lan"
        )
        shutdown = registry.async_get_entity_id(
            "button", DOMAIN, "readynas_wake.test_shutdown"
        )
        assert wake and shutdown

        # An invalid MAC report must not wipe the cached interfaces.
        data = snapshot()
        data["os_data"]["mac_address"] = "Unknown"
        api.get_health_info.return_value = data
        await coordinator.async_refresh()
        assert entry.data[CONF_WAKE_MAC_ADDRESSES] == expected

        # Rebuild the runtime coordinator while the NAS is offline.
        api.get_health_info.side_effect = ReadyNASAPIError("offline")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        replacement = hass.data[DOMAIN][entry.entry_id]
        assert replacement is not coordinator
        assert replacement.wake_mac_addresses == tuple(expected)
        assert hass.states.get(wake).state != "unavailable"
        assert hass.states.get(shutdown).state == "unavailable"

        # Exercise the real button service but intercept the network action.
        calls = async_mock_service(hass, "wake_on_lan", "send_magic_packet")
        await hass.services.async_call(
            "button", "press", {"entity_id": wake}, blocking=True
        )
        assert [call.data["mac"] for call in calls] == expected
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_power_switch_observed_state_and_commands(hass, probe):
    """Power follows observed reachability, not commands or API readiness."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="ReadyNAS Power Test",
        data={"host": "power.test", "username": "admin", "password": "test",
              CONF_WAKE_MAC_ADDRESSES: ["00:11:22:33:44:55"]},
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.readynaslocal.ReadyNASAPI") as api_class,
        patch("custom_components.readynaslocal.coordinator.monotonic", return_value=0) as clock,
    ):
        api = api_class.return_value
        offline = ReadyNASAPIError("timeout", connection_failure=True)
        backoff = ReadyNASAPIError("backoff", retry_backoff=True)
        api.get_health_info = AsyncMock(side_effect=offline)
        api.get_fan_mode = AsyncMock(return_value="balanced")
        api.shutdown_nas = AsyncMock(return_value=True)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]
        for _ in range(20):
            if coordinator.last_exception is not None:
                break
            await asyncio.sleep(0)
        await hass.async_block_till_done()

        registry = er.async_get(hass)
        power = registry.async_get_entity_id(
            "switch", DOMAIN, "readynas_power.test_power"
        )
        wake = registry.async_get_entity_id(
            "button", DOMAIN, "readynas_power.test_wake_on_lan"
        )
        shutdown = registry.async_get_entity_id(
            "button", DOMAIN, "readynas_power.test_shutdown"
        )
        assert power and wake and shutdown
        assert hass.states.get(power).state == "unknown"
        assert hass.states.get(power).attributes["icon"] == "mdi:power"
        assert hass.states.get(wake).attributes["icon"] == "mdi:power-on"
        assert hass.states.get(shutdown).attributes["icon"] == "mdi:power-off"

        # A skipped API poll still probes ICMP. A short miss must not
        # prematurely infer off.
        clock.return_value = 30
        api.get_health_info.side_effect = backoff
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "unknown"
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "switch", "turn_off", {"entity_id": power}, blocking=True
            )
        api.shutdown_nas.assert_not_awaited()

        clock.return_value = 90
        api.get_health_info.side_effect = offline
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "off"
        assert hass.states.get(shutdown).state == "unavailable"

        calls = async_mock_service(hass, "wake_on_lan", "send_magic_packet")
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": power}, blocking=True
        )
        assert [call.data["mac"] for call in calls] == ["00:11:22:33:44:55"]
        assert hass.states.get(power).state == "off"

        # The network comes up before the management API. Even during
        # API backoff the Power switch must already show on.
        probe.return_value = True
        api.get_health_info.side_effect = backoff
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "on"
        assert hass.states.get(shutdown).state == "unavailable"
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "switch", "turn_off", {"entity_id": power}, blocking=True
            )
        api.shutdown_nas.assert_not_awaited()

        api.get_health_info.side_effect = None
        api.get_health_info.return_value = snapshot()
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "on"
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": power}, blocking=True
        )
        assert len(calls) == 1
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": power}, blocking=True
        )
        api.shutdown_nas.assert_awaited_once()
        assert hass.states.get(power).state == "on"

        probe.return_value = False
        clock.return_value = 100
        api.get_health_info.side_effect = offline
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "on"
        clock.return_value = 130
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "on"
        clock.return_value = 161
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "off"
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": power}, blocking=True
        )
        api.shutdown_nas.assert_awaited_once()

        # Auth failure is not proof of power-off. A successful health
        # response still establishes on even if the fan endpoint fails.
        api.get_health_info.side_effect = ReadyNASAPIError(
            "unauthorised", auth_failure=True
        )
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "unknown"
        api.get_health_info.side_effect = None
        api.get_fan_mode.side_effect = ReadyNASAPIError("fan unavailable")
        await coordinator.async_refresh()
        assert hass.states.get(power).state == "on"
        assert not coordinator.last_update_success
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_volume_entities_and_low_space_agree(hass):
    """Keep existing entity IDs, fixed GB units, and a consistent percentage."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="ReadyNAS Storage Test",
        data={"host": "storage.test", "username": "admin", "password": "test"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.readynaslocal.ReadyNASAPI") as api_class:
        api = api_class.return_value
        data = snapshot()
        data["volumes"][0].update(
            capacity_gb=2000, free_gb=150, used_gb=1850,
            used_percentage=92.5, data_used_gb=1800,
        )
        api.get_health_info = AsyncMock(return_value=data)
        api.get_fan_mode = AsyncMock(return_value="balanced")
        assert await hass.config_entries.async_setup(entry.entry_id)
        coordinator = hass.data[DOMAIN][entry.entry_id]
        for _ in range(20):
            if coordinator.last_update_success:
                break
            await asyncio.sleep(0)
        await hass.async_block_till_done()
        registry = er.async_get(hass)

        def metric(key):
            entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, f"readynas_storage.test_volume_data_{key}"
            )
            assert entity_id
            return hass.states.get(entity_id)

        low = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{entry.entry_id}_volume_low_space"
        )
        volume = registry.async_get_entity_id(
            "sensor", DOMAIN, "readynas_storage.test_volume_data"
        )
        assert low and volume
        for key, value in (("capacity_gb", 2000), ("free_gb", 150),
                           ("used_gb", 1850)):
            state = metric(key)
            assert state.attributes["unit_of_measurement"] == "GB"
            assert float(state.state) == value
        assert float(metric("used_percentage").state) == 92.5
        assert hass.states.get(low).state == "on"
        assert hass.states.get(low).attributes["used_percentage"] == 92.5
        assert hass.states.get(volume).attributes["used_gb"] == 1850
        assert hass.states.get(volume).attributes["data_used_gb"] == 1800

        for used, expected in [(90, "off"), (90.1, "on"), (None, "unknown")]:
            data = snapshot()
            data["volumes"][0].update(
                capacity_gb=2000, free_gb=None if used is None else 2000*(1-used/100),
                used_gb=None if used is None else 2000*used/100,
                used_percentage=used,
            )
            api.get_health_info.return_value = data
            await coordinator.async_refresh()
            state = metric("used_percentage")
            assert hass.states.get(low).state == expected
            if used is None:
                assert state.state == "unknown"
                assert hass.states.get(volume).attributes["free_gb"] is None
            else:
                assert float(state.state) == used
        assert await hass.config_entries.async_unload(entry.entry_id)
