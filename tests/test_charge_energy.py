"""The charging energy sensor in a real Home Assistant instance. Needs pytest-homeassistant."""
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("pytest_homeassistant")

from homeassistant.core import State
from pytest_homeassistant.common import MockConfigEntry, mock_restore_cache_with_extra_data
from test_api import SAMPLE

from custom_components.carlinko.api import parse_blob
from custom_components.carlinko.const import DOMAIN

ENTITY = "sensor.test_car_charging_energy"
API = "custom_components.carlinko.coordinator.CarlinkoApi"
VEHICLE = {"vehicleId": 1, "vin": "VIN1", "brand": "OMODA", "model": "C5 EV", "licenseNumber": "Test car"}


def _charging(minutes_left):
    """The sample frame, charging at 6.0 kW."""
    b = bytearray.fromhex(SAMPLE)
    b[57] = 1
    b[58:60] = minutes_left.to_bytes(2, "big")
    b[62:64] = (60).to_bytes(2, "big")
    return {**parse_blob(b.hex()), "raw": b.hex()}


async def test_total_grows_while_charging_and_survives_a_restart(hass):
    mock_restore_cache_with_extra_data(
        hass,
        [(State(ENTITY, "100.0"), {"native_value": 100.0, "native_unit_of_measurement": "kWh"})],
    )
    entry = MockConfigEntry(domain=DOMAIN, data={"account": "a", "password": "p"})
    entry.add_to_hass(hass)
    get_state = AsyncMock(return_value=_charging(60))
    with (
        patch(f"{API}.get_vehicles", AsyncMock(return_value=[VEHICLE])),
        patch(f"{API}.get_state", get_state),
        patch(f"{API}.is_online", AsyncMock(return_value=True)),
        patch(f"{API}.get_notices", AsyncMock(return_value=[])),
        patch("custom_components.carlinko.sensor.monotonic") as clock,
    ):
        clock.return_value = 1000.0
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get(ENTITY).state) == 100.0

        clock.return_value = 1300.0  # five minutes at 6 kW
        get_state.return_value = _charging(55)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

        state = hass.states.get(ENTITY)
        assert float(state.state) == pytest.approx(100.5)
        assert state.attributes["device_class"] == "energy"
        assert state.attributes["state_class"] == "total_increasing"

        assert await hass.config_entries.async_unload(entry.entry_id)
