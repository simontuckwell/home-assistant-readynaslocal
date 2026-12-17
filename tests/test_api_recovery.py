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


if __name__ == "__main__":
    unittest.main()
