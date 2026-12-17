"""Asynchronous client for the ReadyNAS management API."""

import asyncio
import base64
import logging
import math
import re
import time
import xml.etree.ElementTree as ET

import aiohttp

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 10
MIN_BACKOFF = 30
MAX_BACKOFF = 300
AUTH_BACKOFF = 300


# ReadyNAS volume sizes are reported in KiB. Home Assistant's GB is decimal.
_KIB_TO_GB = 1024 / 1_000_000_000


def _volume_size_kib(props, field):
    """Read a nonnegative finite size, without treating missing data as zero."""
    try:
        value = float(props.findtext(field))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _volume_storage(props):
    """Calculate consistent occupancy before converting sizes for HA."""
    capacity = _volume_size_kib(props, "Capacity")
    free = _volume_size_kib(props, "Free")
    data_used = _volume_size_kib(props, "DataUsedKB")
    if capacity is not None and free is not None and free > capacity:
        # Inconsistent readings must not masquerade as an empty volume.
        free = None
    used = capacity - free if capacity is not None and free is not None else None
    percentage = used / capacity * 100 if used is not None and capacity > 0 else None

    def to_gb(value):
        return value * _KIB_TO_GB if value is not None else None

    return {
        "capacity_gb": to_gb(capacity),
        "free_gb": to_gb(free),
        "used_gb": to_gb(used),
        "used_percentage": percentage,
        # Preserve the separately reported data usage for diagnostics. It may
        # differ from occupied volume space (snapshots, metadata, allocation).
        "data_used_gb": to_gb(data_used),
    }


class ReadyNASAPIError(Exception):
    """The NAS could not complete an API request."""

    def __init__(self, message, *, auth_failure=False, connection_failure=False, retry_backoff=False):
        super().__init__(message)
        self.auth_failure = auth_failure
        self.connection_failure = connection_failure
        self.retry_backoff = retry_backoff


class ReadyNASAPI:
    def __init__(self, host, username, password, use_ssl=False, ignore_ssl_errors=True):
        """Initialize API connection with optional SSL settings."""
        self.host = host
        self.username = username
        self.password = password
        self.use_ssl = use_ssl
        self.ignore_ssl_errors = ignore_ssl_errors
        self.protocol = "https" if use_ssl else "http"
        self.url = f"{self.protocol}://{host}/dbbroker"
        self.admin_url = f"{self.protocol}://{host}/admin/"
        self.csrf_token = None
        self._cookie_jar = None
        self._request_lock = asyncio.Lock()
        self._failure_count = 0
        self._retry_at = 0.0

    @property
    def _authorization(self):
        credentials = f"{self.username}:{self.password}"
        return f"Basic {base64.b64encode(credentials.encode()).decode()}"

    def _invalidate_auth(self):
        """Discard the entire authentication context, not just the token."""
        self.csrf_token = None
        if self._cookie_jar is not None:
            self._cookie_jar.clear()

    def _record_failure(self, error):
        """Suppress requests from every poller until the NAS can be retried."""
        self._invalidate_auth()
        self._failure_count += 1
        delay = min(MAX_BACKOFF, MIN_BACKOFF * 2 ** min(self._failure_count - 1, 4))
        if error.auth_failure:
            delay = max(delay, AUTH_BACKOFF)
        self._retry_at = time.monotonic() + delay
        if self._failure_count == 1:
            _LOGGER.warning(
                "ReadyNAS %s unavailable: %s; retrying with backoff",
                self.host,
                error,
            )
        else:
            _LOGGER.debug("ReadyNAS %s still unavailable: %s", self.host, error)

    async def _get_csrf_token(self, session):
        """Get a token using the same cookie jar as subsequent API requests."""
        headers = {
            "Authorization": self._authorization,
            "User-Agent": "HomeAssistant-ReadyNAS",
        }
        async with session.get(
            self.admin_url, headers=headers, ssl=not self.ignore_ssl_errors
        ) as response:
            if response.status in (401, 403, 423, 429):
                raise ReadyNASAPIError(
                    f"Admin authentication rejected (HTTP {response.status})",
                    auth_failure=True,
                )
            if response.status != 200:
                raise ReadyNASAPIError(f"Admin page returned HTTP {response.status}")
            match = re.search(
                r'csrfInsert\("csrfpId",\s*"([^"]+)"\);', await response.text()
            )
            if not match:
                raise ReadyNASAPIError("CSRF token not found", auth_failure=True)
            self.csrf_token = match.group(1)

    async def _request(self, xml_payload, *, write=False):
        """Serialize API calls, recover expired authentication and back off offline.

        Read requests may be retried once after explicit token rejection.
        Never automatically replay a command that changes NAS state.
        """
        async with self._request_lock:
            if time.monotonic() < self._retry_at:
                raise ReadyNASAPIError("NAS temporarily unavailable (retry backoff)", retry_backoff=True)

            # ReadyNAS is a local appliance and may be configured by IP address.
            # Retain cookies between requests, but close all sockets after each call.
            if self._cookie_jar is None:
                self._cookie_jar = aiohttp.CookieJar(unsafe=True)

            try:
                async with aiohttp.ClientSession(
                    cookie_jar=self._cookie_jar,
                    timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                ) as session:
                    for attempt in range(2):
                        if not self.csrf_token:
                            await self._get_csrf_token(session)
                        headers = {
                            "X-Requested-With": "XMLHttpRequest",
                            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                            "Authorization": self._authorization,
                            "csrfpId": self.csrf_token,
                        }
                        async with session.post(
                            self.url,
                            headers=headers,
                            data=xml_payload,
                            ssl=not self.ignore_ssl_errors,
                            allow_redirects=False,
                        ) as response:
                            if response.status in (401, 403):
                                self._invalidate_auth()
                                if not write and attempt == 0:
                                    continue
                                raise ReadyNASAPIError(
                                    f"API authentication rejected (HTTP {response.status})",
                                    auth_failure=True,
                                )
                            if response.status != 200:
                                raise ReadyNASAPIError(
                                    f"API returned HTTP {response.status}",
                                    auth_failure=response.status in (423, 429),
                                )
                            body = await response.text()
                            if not write:
                                try:
                                    ET.fromstring(body)
                                except ET.ParseError as err:
                                    raise ReadyNASAPIError(
                                        "Empty or invalid XML response from NAS"
                                    ) from err
                        if self._failure_count:
                            _LOGGER.info("ReadyNAS %s is responding again", self.host)
                        self._failure_count = 0
                        self._retry_at = 0.0
                        return body
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                error = ReadyNASAPIError(
                    f"Connection failed: {type(err).__name__}",
                    connection_failure=(
                        isinstance(err, (aiohttp.ClientConnectionError, asyncio.TimeoutError))
                        and not isinstance(err, aiohttp.ClientSSLError)
                    ),
                )
                self._record_failure(error)
                raise error from err
            except ReadyNASAPIError as err:
                self._record_failure(err)
                raise

    async def get_health_info(self):
        """Retrieve system health, volume and OS data."""
        health_data = await self._get_basic_health() or {}
        volume_data = await self.get_volume_info()
        if volume_data is not None:
            health_data["volumes"] = volume_data
        os_data = await self.get_os_info()
        if os_data:
            health_data["os_data"] = os_data
        return health_data

    async def parse_health_info(self, xml_data):
        """Parse ReadyNAS XML health data and extract key metrics asynchronously."""
        root = ET.fromstring(xml_data)

        parsed_data = {"fan_speed": None, "cpu_temp": None, "disks": []}

        for enclosure in root.findall(".//Enclosure_Health"):
            temp_element = enclosure.find(".//Temperature")
            if temp_element is not None:
                parsed_data["cpu_temp"] = int(temp_element.find("temp_value").text)

            fan_element = enclosure.find(".//Fan")
            if fan_element is not None:
                parsed_data["fan_speed"] = int(fan_element.find("fan_speed").text)

            for disk in enclosure.findall(".//Disk"):
                disk_data = {
                    "model": disk.find("disk_model").text
                    if disk.find("disk_model") is not None
                    else "Unknown",
                    "temperature": int(disk.find("disk_temperature").text)
                    if disk.find("disk_temperature") is not None
                    else None,
                    "status": disk.find("disk_status").text
                    if disk.find("disk_status") is not None
                    else "Unknown",
                    "capacity": int(disk.find("disk_capacity").text)
                    if disk.find("disk_capacity") is not None
                    else None,
                }
                parsed_data["disks"].append(disk_data)

        return parsed_data

    async def get_os_info(self):
        """Get OS data from the NAS."""
        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>             <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1740683609000" dst="nas">                <xs:transaction id="njl_id_265">                    <xs:get id="njl_id_264" resource-id="SystemInfo" resource-type="SystemInfo"></xs:get>                </xs:transaction>            </xs:nml>"""
        return await self.parse_os_info(await self._request(xml_payload))

    async def parse_os_info(self, xml_data):
        """Parse ReadyNAS XML OS data and extract key metrics asynchronously."""
        root = ET.fromstring(xml_data)

        os_data = {"model": None, "firmware_name": None, "firmware_version": None, "serial_number": None, "uptime": None, "mac_address": None}

        for system_info in root.findall(".//SystemInfo"):
            os_data = {
                "model": system_info.findtext("Model", "Unknown"),
                "firmware_name": system_info.findtext("Firmware_Name", "Unknown"),
                "firmware_version": system_info.findtext("Firmware_Version", "Unknown"),
                "serial_number": system_info.findtext("Serial", "Unknown"),
                "uptime": system_info.findtext("System_Uptime", "Unknown"),
                "mac_address": system_info.findtext("MAC_Address", "Unknown"),
            }

        return os_data

    async def _get_basic_health(self):
        """Get basic health information from the NAS."""
        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>
            <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1739644512000" dst="nas">
                <xs:transaction id="njl_id_2912">
                    <xs:get id="njl_id_2911" resource-id="HealthInfo" resource-type="Health_Collection" />
                </xs:transaction>
            </xs:nml>"""
        return await self.parse_health_info(await self._request(xml_payload))

    async def get_volume_info(self):
        """Retrieve volume info asynchronously."""
        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>
            <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1740071202000" dst="nas">
                <xs:transaction id="njl_id_281">
                    <xs:get id="njl_id_280" resource-id="Volumes" resource-type="Volume_Collection"/>
                </xs:transaction>
            </xs:nml>"""
        return await self.parse_volume_info(await self._request(xml_payload))

    async def parse_volume_info(self, xml_data):
        """Parse ReadyNAS XML volume data and extract metrics asynchronously."""
        root = ET.fromstring(xml_data)
        volumes = []

        for volume in root.findall(".//Volume"):
            props = volume.find("Property_List")
            if props is not None:
                volume_data = {
                    "name": props.findtext("Volume_Name", "Unknown"),
                    "raid_level": props.findtext("RAID_Level", "Unknown"),
                    "health": props.findtext("Health", "Unknown"),
                    **_volume_storage(props),
                    "encryption_enabled": (
                        (encryption := props.find("Encryption")) is not None
                        and encryption.get("enabled", "0") == "1"
                    ),
                    "auto_expand": props.findtext("AutoExpand", "off") == "on",
                    "quota_enabled": props.findtext("Quota", "off") == "on",
                    "resilver_progress": (
                        float(props.findtext("ResilverProgress"))
                        if props.findtext("ResilverProgress")
                        else None
                    ),
                    "resilver_time_remaining_min": (
                        float(props.findtext("ResilverTimeRemainingInMinutes"))
                        if props.findtext("ResilverTimeRemainingInMinutes")
                        else None
                    ),
                }

                # Get RAID configuration
                raid_configs = []
                for raid in volume.findall(".//RAID"):
                    raid_config = {
                        "level": raid.get("LEVEL", "Unknown"),
                        "id": raid.get("ID", "Unknown"),
                        "disks": [
                            disk.get("resource-id") for disk in raid.findall("Disk")
                        ],
                    }
                    raid_configs.append(raid_config)

                volume_data["raid_configs"] = raid_configs
                volumes.append(volume_data)

        return volumes

    async def shutdown_nas(self):
        """Shutdown the NAS system without automatically replaying the command."""
        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>
        <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1584484996000" dst="nas">
            <xs:transaction id="njl_id_1628">
                <xs:custom id="njl_id_1628" name="Halt" resource-id="Shutdown" resource-type="System">
                    <Shutdown halt="true" fsck="false"/>
                </xs:custom>
            </xs:transaction>
        </xs:nml>"""
        await self._request(xml_payload, write=True)
        return True

    async def get_fan_mode(self):
        """Get current fan mode."""
        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>
                <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1740323925000" dst="nas">
                    <xs:transaction id="njl_id_2153">
                        <xs:get id="njl_id_2152" resource-id="FanConfig" resource-type="System">
                    </xs:get>
                    </xs:transaction>
                </xs:nml>"""
        root = ET.fromstring(await self._request(xml_payload))
        fan_config = root.find(".//FanConfig")
        return fan_config.get("mode", "unknown") if fan_config is not None else "unknown"

    async def set_fan_mode(self, mode):
        """Set fan mode to cool, balanced, or quiet."""
        if mode not in ["cool", "balanced", "quiet"]:
            raise ValueError("Invalid fan mode. Must be 'cool', 'balanced', or 'quiet'")
        xml_payload = f"""<?xml version="1.0" encoding="UTF-8"?>
            <xs:nml xmlns:xs="http://www.netgear.com/protocol/transaction/NMLSchema-0.9" xmlns="urn:netgear:nas:readynasd" src="dpv_1740323925000" dst="nas">
                <xs:transaction id="njl_id_2347">
                    <xs:set id="njl_id_2346" resource-id="FanConfig" resource-type="System"><FanConfig mode="{mode}"/></xs:set>
                </xs:transaction>
            </xs:nml>"""
        await self._request(xml_payload, write=True)
        return True
