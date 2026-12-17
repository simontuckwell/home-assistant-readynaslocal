"""Regression tests for ReadyNAS authentication and offline recovery."""

import asyncio
import importlib.util
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer

# Load the API directly: these tests do not require a running Home Assistant.
spec = importlib.util.spec_from_file_location(
    "readynas_api",
    Path(__file__).resolve().parents[1]
    / "custom_components" / "readynaslocal" / "pyreadynas.py",
)
api_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api_module)

ReadyNASAPI = api_module.ReadyNASAPI
ReadyNASAPIError = api_module.ReadyNASAPIError


class TestAPIRecovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.token = "first"
        self.admin_status = 200
        self.api_status = 200
        self.admin_requests = 0
        self.api_requests = 0
        self.body = "<root><SystemInfo><Model>ReadyNAS 104</Model></SystemInfo></root>"
        self.response_delay = 0
        app = web.Application()
        app.router.add_get("/admin/", self.admin)
        app.router.add_post("/dbbroker", self.db)
        self.server = TestServer(app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        self.api = ReadyNASAPI(
            self.server.make_url("/").authority, "admin", "test-password"
        )

    async def admin(self, request):
        self.admin_requests += 1
        response = web.Response(
            status=self.admin_status,
            text=f'csrfInsert("csrfpId", "{self.token}");',
        )
        response.set_cookie("session", self.token)
        return response

    async def db(self, request):
        self.api_requests += 1
        if self.response_delay:
            await asyncio.sleep(self.response_delay)
        if (
            request.headers.get("csrfpId") != self.token
            or request.cookies.get("session") != self.token
        ):
            return web.Response(status=403)
        return web.Response(status=self.api_status, text=self.body)

    async def test_restart_refreshes_token_and_cookie_once(self):
        self.assertEqual((await self.api.get_os_info())["model"], "ReadyNAS 104")
        self.token = "after-restart"
        results = await asyncio.gather(
            self.api.get_os_info(), self.api.get_os_info(), self.api.get_os_info()
        )
        self.assertTrue(all(r["model"] == "ReadyNAS 104" for r in results))
        self.assertEqual(self.admin_requests, 2)
        self.assertEqual(self.api_requests, 5)

    async def test_offline_backoff_shared_across_pollers(self):
        await self.api.get_os_info()
        self.api_status = 503
        with self.assertRaises(ReadyNASAPIError):
            await self.api.get_os_info()
        self.assertIsNone(self.api.csrf_token)
        self.assertGreater(self.api._retry_at, time.monotonic())
        count = self.api_requests
        for method in (self.api.get_os_info, self.api.get_volume_info,
                       self.api.get_fan_mode):
            with self.assertRaises(ReadyNASAPIError) as caught:
                await method()
            self.assertTrue(caught.exception.retry_backoff)
            self.assertFalse(caught.exception.connection_failure)
        self.assertEqual(self.api_requests, count)
        self.api_status = 200
        self.token = "after-outage"
        self.api._retry_at = 0  # Advance past backoff without a real wait.
        self.assertEqual((await self.api.get_os_info())["model"], "ReadyNAS 104")
        self.assertEqual(self.api._failure_count, 0)
        self.assertEqual(self.api._retry_at, 0)

    async def test_rejected_admin_auth_is_not_retried_immediately(self):
        self.admin_status = 401
        with self.assertRaises(ReadyNASAPIError) as caught:
            await self.api.get_os_info()
        self.assertTrue(caught.exception.auth_failure)
        self.assertFalse(caught.exception.connection_failure)
        self.assertGreater(self.api._retry_at - time.monotonic(), 290)
        with self.assertRaises(ReadyNASAPIError):
            await self.api.get_fan_mode()
        self.assertEqual(self.admin_requests, 1)
        self.assertEqual(self.api_requests, 0)

    async def test_empty_xml_invalidates_auth(self):
        self.body = ""
        with self.assertRaises(ReadyNASAPIError):
            await self.api.get_os_info()
        self.assertIsNone(self.api.csrf_token)
        self.assertGreater(self.api._retry_at, time.monotonic())

    async def test_timeout_invalidates_auth(self):
        self.response_delay = 0.2
        with patch.object(api_module, "REQUEST_TIMEOUT", 0.05):
            with self.assertRaises(ReadyNASAPIError) as caught:
                await self.api.get_os_info()
        self.assertTrue(caught.exception.connection_failure)
        self.assertFalse(caught.exception.retry_backoff)
        self.assertIsNone(self.api.csrf_token)
        self.assertGreater(self.api._retry_at, time.monotonic())

    async def test_shutdown_not_replayed_after_auth_rejection(self):
        await self.api.get_os_info()
        self.token = "after-restart"
        count = self.api_requests
        with self.assertRaises(ReadyNASAPIError):
            await self.api.shutdown_nas()
        self.assertEqual(self.api_requests, count + 1)
        self.assertIsNone(self.api.csrf_token)


class TestVolumeAccounting(unittest.IsolatedAsyncioTestCase):
    async def parse(self, fields):
        xml = "<root><Volume><Property_List><Volume_Name>data</Volume_Name>"
        xml += "".join(f"<{key}>{value}</{key}>" for key, value in fields.items())
        xml += "</Property_List></Volume></root>"
        api = ReadyNASAPI("nas.test", "admin", "test")
        return (await api.parse_volume_info(xml))[0]

    async def test_consistent_decimal_units_and_occupancy(self):
        volume = await self.parse({
            "Capacity": 1_000_000_000, "Free": 100_000_000,
            "DataUsedKB": 850_000_000,
        })
        self.assertAlmostEqual(volume["capacity_gb"], 1024)
        self.assertAlmostEqual(volume["free_gb"], 102.4)
        self.assertAlmostEqual(volume["used_gb"], 921.6)
        self.assertAlmostEqual(volume["data_used_gb"], 870.4)
        self.assertAlmostEqual(volume["used_percentage"], 90)
        self.assertFalse(volume["encryption_enabled"])

    async def test_near_full_volume_never_uses_data_counter_as_percentage(self):
        volume = await self.parse({
            "Capacity": 31_232_000_000, "Free": 84_620_000,
            "DataUsedKB": 31_500_000_000,
        })
        self.assertAlmostEqual(volume["used_percentage"], 99.729059, places=4)
        self.assertLessEqual(volume["used_percentage"], 100)
        self.assertAlmostEqual(
            volume["used_gb"] + volume["free_gb"], volume["capacity_gb"]
        )

    async def test_empty_and_full_volume(self):
        for free, expected in [(1000, 0), (0, 100)]:
            with self.subTest(free=free):
                volume = await self.parse({"Capacity": 1000, "Free": free})
                self.assertEqual(volume["used_percentage"], expected)
                self.assertIsNone(volume["data_used_gb"])

    async def test_missing_invalid_and_zero_capacity(self):
        for fields in (
            {"Capacity": 1000},
            {"Capacity": 1000, "Free": 1100},
            {"Capacity": 1000, "Free": -1},
            {"Capacity": 1000, "Free": "NaN"},
            {"Capacity": "bad", "Free": 0},
            {"Capacity": "inf", "Free": 0},
            {"Capacity": 0, "Free": 0},
        ):
            with self.subTest(fields=fields):
                volume = await self.parse(fields)
                self.assertIsNone(volume["used_percentage"])


if __name__ == "__main__":
    unittest.main()
