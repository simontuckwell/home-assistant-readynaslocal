"""Test offline setup, automatic recovery and entity identity in Home Assistant."""

import asyncio
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.readynaslocal.const import DOMAIN
from custom_components.readynaslocal.pyreadynas import ReadyNASAPIError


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
