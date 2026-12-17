"""Switch platform for the CarLinko integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CarlinkoConfigEntry
from .api import caps
from .const import (
    OP_AC_OFF,
    OP_AC_ON,
    OP_DEFOG_OFF,
    OP_DEFOG_ON,
    OP_ENGINE_OFF,
    OP_ENGINE_ON,
    OP_PURIFIER_OFF,
    OP_PURIFIER_ON,
    OP_REAR_DEFOG_OFF,
    OP_REAR_DEFOG_ON,
    OP_STEER_HEAT_OFF,
    OP_STEER_HEAT_ON,
    OP_SUNSHADE_CLOSE,
    OP_SUNSHADE_OPEN,
    OP_WINDSHIELD_HEAT_OFF,
    OP_WINDSHIELD_HEAT_ON,
)
from .entity import CarlinkoEntity


@dataclass(frozen=True, kw_only=True)
class CarlinkoSwitchDescription(SwitchEntityDescription):
    """Describes a CarLinko switch entity."""

    cap: str
    is_on_fn: Callable[[dict], bool | None]
    on_opcode: str
    off_opcode: str


SWITCH_DESCRIPTIONS: tuple[CarlinkoSwitchDescription, ...] = (
    # ponytail: A/C opcodes are a static decode (opcodes.md); confirm with
    # tools/cli.py send before trusting.
    CarlinkoSwitchDescription(
        key="climate",
        cap="ac",
        device_class=SwitchDeviceClass.SWITCH,
        is_on_fn=lambda d: d["ac_on"],
        on_opcode=OP_AC_ON,
        off_opcode=OP_AC_OFF,
    ),
    # state from b42 (front defrost), per jebentancour; unconfirmed on the C5
    CarlinkoSwitchDescription(
        key="defog",
        cap="defog",
        icon="mdi:car-defrost-front",
        is_on_fn=lambda d: d["defrost_front"],
        on_opcode=OP_DEFOG_ON,
        off_opcode=OP_DEFOG_OFF,
    ),
    # ponytail: everything below is a static decode (jebentancour), unconfirmed on any car
    CarlinkoSwitchDescription(
        key="windshield_heat",
        cap="windshield_heat",
        icon="mdi:car-windshield",
        is_on_fn=lambda d: d["windshield_heat"],
        on_opcode=OP_WINDSHIELD_HEAT_ON,
        off_opcode=OP_WINDSHIELD_HEAT_OFF,
    ),
    CarlinkoSwitchDescription(
        key="steer_heat",
        cap="steer_heat",
        icon="mdi:steering",
        is_on_fn=lambda d: d["steer_heat"],
        on_opcode=OP_STEER_HEAT_ON,
        off_opcode=OP_STEER_HEAT_OFF,
    ),
    CarlinkoSwitchDescription(
        key="purifier",
        cap="purify",
        icon="mdi:air-purifier",
        is_on_fn=lambda d: d["air_purifier"],
        on_opcode=OP_PURIFIER_ON,
        off_opcode=OP_PURIFIER_OFF,
    ),
    CarlinkoSwitchDescription(
        key="rear_defog",
        cap="rear_defog",
        icon="mdi:car-defrost-rear",
        is_on_fn=lambda d: d["rear_defog"],
        on_opcode=OP_REAR_DEFOG_ON,
        off_opcode=OP_REAR_DEFOG_OFF,
    ),
    # on = shade open; one opcode pair and no position, so a switch rather than a cover
    CarlinkoSwitchDescription(
        key="sunshade",
        cap="sunshade",
        icon="mdi:blinds-horizontal",
        is_on_fn=lambda d: d["sunshade"],
        on_opcode=OP_SUNSHADE_OPEN,
        off_opcode=OP_SUNSHADE_CLOSE,
    ),
    CarlinkoSwitchDescription(
        key="engine",
        cap="engine",
        icon="mdi:engine",
        is_on_fn=lambda d: None if d["engine_rpm"] is None else d["engine_rpm"] > 0,
        on_opcode=OP_ENGINE_ON,
        off_opcode=OP_ENGINE_OFF,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CarlinkoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches each vehicle actually supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        CarlinkoSwitch(coordinator, vehicle_id, description)
        for vehicle_id, data in coordinator.data.items()
        for description in SWITCH_DESCRIPTIONS
        if caps(data["vehicle"]).get(description.cap)
    )


class CarlinkoSwitch(CarlinkoEntity, SwitchEntity):
    """A remote-control switch backed by an on/off opcode pair."""

    entity_description: CarlinkoSwitchDescription

    def __init__(
        self, coordinator, vehicle_id: str, description: CarlinkoSwitchDescription
    ) -> None:
        super().__init__(coordinator, vehicle_id)
        self.entity_description = description
        self._attr_translation_key = description.key
        self._attr_unique_id = f"{self.vin}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return True when the feature is on, None when the car does not say."""
        return self.entity_description.is_on_fn(self.state_data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.send(self.vehicle_id, self.entity_description.on_opcode)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.send(self.vehicle_id, self.entity_description.off_opcode)
