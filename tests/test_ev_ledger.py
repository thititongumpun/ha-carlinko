"""docs/ev-ledger.yaml loaded into a real Home Assistant instance. Needs pytest-homeassistant."""
from pathlib import Path

import pytest
import yaml

pytest.importorskip("pytest_homeassistant")

from homeassistant.setup import async_setup_component

PACKAGE = Path(__file__).resolve().parents[1] / "docs" / "ev-ledger.yaml"
TOLLS = "sensor.easy_pass_1kk_1111_easy_pass_monthly_spend"


@pytest.fixture
def expected_lingering_timers():
    """The month-end automation and monthly meters stay scheduled when the test ends."""
    return True


async def test_ledger_splits_home_and_public_and_adds_tolls(hass):
    def energy(kwh):
        hass.states.async_set(
            "sensor.car1_charging_energy", kwh,
            {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"},
        )

    def odometer(km):
        hass.states.async_set(
            "sensor.car1_odometer", km,
            {"unit_of_measurement": "km", "device_class": "distance", "state_class": "total_increasing"},
        )

    def value(entity):
        return float(hass.states.get(entity).state)

    energy(100)
    odometer(5000)
    hass.states.async_set("binary_sensor.car1_charging", "off")
    hass.states.async_set("device_tracker.car1_location", "home")
    hass.states.async_set(TOLLS, "unknown")

    config = yaml.safe_load(PACKAGE.read_text("utf-8").replace("CAR", "car1").replace("PLATE", "1kk_1111"))
    for domain in config:
        assert await async_setup_component(hass, domain, config), domain
    await hass.async_block_till_done()
    for name, price in (("home", 4.2), ("public", 7.5)):
        await hass.services.async_call(
            "input_number", "set_value",
            {"entity_id": f"input_number.ev_ledger_price_{name}", "value": price}, blocking=True,
        )

    hass.states.async_set("device_tracker.car1_location", "not_home")
    hass.states.async_set("binary_sensor.car1_charging", "on")
    await hass.async_block_till_done()
    energy(110)
    await hass.async_block_till_done()
    hass.states.async_set("device_tracker.car1_location", "home")  # the next charge is at home
    await hass.async_block_till_done()
    energy(130)
    odometer(5200)
    await hass.async_block_till_done()

    assert value("sensor.ev_ledger_energy_public") == 10
    assert value("sensor.ev_ledger_energy_home") == 20
    assert value("sensor.ev_ledger_charging") == pytest.approx(159)  # 20 x 4.2 + 10 x 7.5
    assert hass.states.get("sensor.ev_ledger_total").state == "unavailable"  # tolls not known yet

    hass.states.async_set(TOLLS, "141.0")
    await hass.async_block_till_done()
    assert value("sensor.ev_ledger_total") == pytest.approx(300)
    assert value("sensor.ev_ledger_cost_per_km") == pytest.approx(1.5)
