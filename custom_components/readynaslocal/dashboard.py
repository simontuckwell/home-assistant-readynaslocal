"""Serve the optional ReadyNAS dashboard card without affecting monitoring."""

import logging
from pathlib import Path

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
CARD_PATH = "/readynaslocal/readynas-card.js"
CARD_URL = f"{CARD_PATH}?v=1"


async def async_register_card(hass: HomeAssistant) -> None:
    """Register once per HA process; leave headless installations alone."""
    if "http" not in hass.config.components:
        return

    try:
        from homeassistant.components.http import StaticPathConfig

        # Expose only the bundled JS, never the integration directory.
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    CARD_PATH, str(Path(__file__).parent / "www" / "readynas-card.js"), False
                )
            ]
        )
    except Exception:
        _LOGGER.exception("Could not serve the optional ReadyNAS dashboard card")
        return

    if "lovelace" not in hass.config.components:
        return

    try:
        from homeassistant.components.lovelace import LOVELACE_DATA
        from homeassistant.components.lovelace.resources import ResourceStorageCollection

        resources = hass.data[LOVELACE_DATA].resources
        if not isinstance(resources, ResourceStorageCollection):
            _LOGGER.info("YAML resources: add %s as a JavaScript module", CARD_URL)
            return

        # Do not create items until the existing resource store has been loaded.
        await resources.async_get_info()
        for resource in resources.async_items():
            if resource["url"].split("?", 1)[0] == CARD_PATH:
                if resource["url"] != CARD_URL or resource.get("type") != "module":
                    await resources.async_update_item(
                        resource["id"], {"url": CARD_URL, "res_type": "module"}
                    )
                return
        await resources.async_create_item({"url": CARD_URL, "res_type": "module"})
    except Exception:
        _LOGGER.exception(
            "Could not register the optional ReadyNAS card; add %s as a JavaScript module",
            CARD_URL,
        )
