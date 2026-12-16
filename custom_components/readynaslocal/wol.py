"""MAC address validation for Wake-on-LAN."""

import re

CONF_WAKE_MAC_ADDRESSES = "wake_mac_addresses"

_MAC_PATTERN = re.compile(
    r"(?:[0-9a-f]{12}|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|"
    r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2})",
    re.IGNORECASE,
)


def normalise_mac_addresses(value: str | list[str] | None) -> tuple[str, ...]:
    """Return unique, canonical, nonzero unicast MAC addresses."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        return ()
    addresses = set()
    for candidate in value:
        if not isinstance(candidate, str):
            continue
        candidate = candidate.strip()
        if not _MAC_PATTERN.fullmatch(candidate):
            continue
        raw = bytes.fromhex(candidate.replace(":", "").replace("-", ""))
        if not any(raw) or raw[0] & 1:
            continue
        addresses.add(raw.hex(":"))
    return tuple(sorted(addresses))
