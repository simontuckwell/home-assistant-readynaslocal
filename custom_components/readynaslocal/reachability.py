"""Lightweight reachability check when the management API is unavailable."""

import asyncio
from urllib.parse import urlsplit

from icmplib import ICMPLibError, SocketPermissionError, async_ping


async def async_probe_host(host: str) -> bool | None:
    """Return True for a reply, False for no reply, None for probe errors.

    Prefer unprivileged ICMP and fall back to raw ICMP if permitted.
    DNS/permission errors are not proof that the NAS is powered off.
    """
    try:
        address = urlsplit(f"//{host}").hostname
    except ValueError:
        return None
    if not address:
        return None
    try:
        async with asyncio.timeout(3):
            try:
                result = await async_ping(
                    address, count=1, timeout=1, privileged=False
                )
            except SocketPermissionError:
                result = await async_ping(
                    address, count=1, timeout=1, privileged=True
                )
            return result.is_alive
    except (ICMPLibError, OSError, TimeoutError):
        return None
