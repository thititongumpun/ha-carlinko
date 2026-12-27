"""Remote-control refusals in a real HA instance with simulated vehicle replies."""

from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("pytest_homeassistant")

from homeassistant.components import persistent_notification
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.carlinko.api import CarlinkoApi
from custom_components.carlinko.const import DOMAIN
from custom_components.carlinko.diagnostics import async_get_config_entry_diagnostics
from custom_components.carlinko.permission import PermissionAlerts


@pytest.mark.parametrize("lang", ["en", "th"])
async def test_notifications_and_diagnostics(hass, lang):
    hass.config.language = lang
    vehicles = [
        {"vehicleId": vid, "deviceSn": "private-sn", "vin": "vin-" + vid, "model": "Test"}
        for vid in ("private-a", "private-b")
    ]
    entry = MockConfigEntry(domain=DOMAIN, data={"account": "private-account", "password": "private-pass"})
    entry.add_to_hass(hass)
    with (
        patch.object(CarlinkoApi, "get_vehicles", return_value=vehicles),
        patch.object(CarlinkoApi, "get_state", return_value={}),
        patch.object(CarlinkoApi, "is_online", return_value=True),
        patch.object(CarlinkoApi, "get_notices", return_value=[]),
        patch.object(CarlinkoApi, "locate", return_value=None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    api = coordinator.api
    api.user_id = AsyncMock(return_value="")
    api.login = AsyncMock(return_value="private-token")
    replies = iter(["44", "44", "44", "44", "44", "44", "96", "", "00", "44", "00", "44", "44"])

    async def post_control(vid, sn, data):
        if data == "77":
            return ""
        result = next(replies)
        return f"{sn}__{data}{result}" if result else ""

    api._post_control = post_control
    coordinator.async_request_refresh = AsyncMock()
    with (
        patch.object(persistent_notification, "async_create", wraps=persistent_notification.async_create) as create,
        patch.object(persistent_notification, "async_dismiss", wraps=persistent_notification.async_dismiss) as dismiss,
        patch("custom_components.carlinko.coordinator.asyncio") as clock,
    ):
        clock.sleep = AsyncMock()
        for vid in ["private-a", "private-a", "private-b"]:
            with pytest.raises(HomeAssistantError, match="0x44"):
                await coordinator.send(vid, "740100")
        assert create.call_count == 2
        first, second = [c.args[3] for c in create.call_args_list]
        assert first != second
        message = create.call_args.args[1]
        assert ("th/#faq" in message) == (lang == "th")
        assert "Disable" in message and "Enable" in message
        assert "private-" not in str(create.call_args_list)
        with pytest.raises(HomeAssistantError, match="key detected"):
            await coordinator.send("private-a", "740100")
        await coordinator.send("private-a", "740100")  # empty response
        dismiss.assert_not_called()
        await coordinator.send("private-a", "740100")  # confirmed
        dismiss.assert_called_once_with(hass, first)
        await coordinator.send("private-b", "740100")  # recovered after one login
        dismiss.assert_called_with(hass, second)
        assert create.call_count == 2
        assert await async_get_config_entry_diagnostics(hass, entry) == {
            "permission_44": {
                "car 1": {"counts": {"retry_denied": 2}, "unresolved": False},
                "car 2": {"counts": {"retry_denied": 1, "recovered_after_login": 1}, "unresolved": False},
            }
        }
        with pytest.raises(HomeAssistantError):
            await coordinator.send("private-a", "740100")
        assert create.call_count == 3
        assert await hass.config_entries.async_unload(entry.entry_id)
        dismiss.assert_called_with(hass, create.call_args.args[3])


async def test_login_limit_replaces_recovery_steps_without_adding_a_second_notice(hass):
    alerts = PermissionAlerts(hass)
    with patch.object(persistent_notification, "async_create") as create:
        alerts.denied("car 1", "fresh_session")
        notice_id = create.call_args.args[3]
        alerts.denied("car 1", "login_limited")
        _, message, _, updated_id = create.call_args.args
        assert notice_id == updated_id
        assert "Wait an hour" in message and "Disable" not in message
        assert alerts.diagnostics()["car 1"]["unresolved"] is True
