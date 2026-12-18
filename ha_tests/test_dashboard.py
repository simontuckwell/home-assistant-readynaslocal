"""Optional dashboard setup must be safe for existing resources and headless HA."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.components.lovelace.resources import (
    ResourceStorageCollection,
    ResourceYAMLCollection,
)

from custom_components.readynaslocal.dashboard import (
    CARD_PATH,
    CARD_URL,
    async_register_card,
)


def fake_hass(resources, components=("http", "lovelace")):
    return SimpleNamespace(
        config=SimpleNamespace(components=set(components)),
        http=SimpleNamespace(async_register_static_paths=AsyncMock()),
        data={LOVELACE_DATA: SimpleNamespace(resources=resources)},
    )


def storage_resources(items):
    resources = MagicMock(spec=ResourceStorageCollection)
    resources.async_items.return_value = items
    resources.async_get_info = AsyncMock()
    resources.async_create_item = AsyncMock()
    resources.async_update_item = AsyncMock()
    return resources


async def test_register_bundled_card_preserves_existing_resources():
    resources = storage_resources([{"id": "other", "url": "/local/other.js", "type": "module"}])
    hass = fake_hass(resources)
    await async_register_card(hass)
    paths = hass.http.async_register_static_paths.await_args.args[0]
    assert len(paths) == 1
    assert paths[0].url_path == CARD_PATH
    assert paths[0].path.endswith("/www/readynas-card.js")
    resources.async_get_info.assert_awaited_once()
    resources.async_create_item.assert_awaited_once_with({"url": CARD_URL, "res_type": "module"})
    resources.async_update_item.assert_not_awaited()


async def test_register_existing_card_and_upgrade():
    for url, update in ((CARD_URL, False), (CARD_PATH + "?v=0", True)):
        resources = storage_resources([{"id": "ours", "url": url, "type": "module"}])
        await async_register_card(fake_hass(resources))
        resources.async_create_item.assert_not_awaited()
        if update:
            resources.async_update_item.assert_awaited_once_with(
                "ours", {"url": CARD_URL, "res_type": "module"}
            )
        else:
            resources.async_update_item.assert_not_awaited()


async def test_yaml_and_headless():
    yaml = ResourceYAMLCollection([{"url": "/local/other.js", "type": "module"}])
    hass = fake_hass(yaml)
    await async_register_card(hass)
    hass.http.async_register_static_paths.assert_awaited_once()
    assert yaml.async_items() == [{"url": "/local/other.js", "type": "module"}]
    headless = fake_hass(None, ())
    await async_register_card(headless)
    headless.http.async_register_static_paths.assert_not_awaited()


async def test_optional_registration_failure_is_nonfatal():
    resources = storage_resources([])
    hass = fake_hass(resources)
    resources.async_get_info.side_effect = RuntimeError("broken resource store")
    await async_register_card(hass)
    resources.async_create_item.assert_not_awaited()
    hass.http.async_register_static_paths.side_effect = OSError("could not serve")
    await async_register_card(hass)
