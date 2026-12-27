"""Data update coordinator for the CarLinko integration."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    CarlinkoApi,
    CarlinkoAuthError,
    CarlinkoError,
    CarlinkoPermissionError,
    caps,
    fix_location,
    frame_ok,
    last_charge,
    merge_push,
)
from .const import CONF_TOKEN, DOMAIN, LOCATE_EVERY, SCAN_INTERVAL
from .permission import PermissionAlerts
from .push import PushSocket

_LOGGER = logging.getLogger(__name__)


class CarlinkoCoordinator(DataUpdateCoordinator[dict[str, dict]]):
    """Fetch vehicle list, state and (throttled) location for all vehicles."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: CarlinkoApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=SCAN_INTERVAL),
        )
        self.api = api
        self.permissions = PermissionAlerts(hass)
        entry.async_on_unload(self.permissions.unload)
        self._tick = 0
        self._labels: dict[str, str] = {}
        self.push_enabled = False
        self._fix_at: dict[str, float] = {}  # monotonic time of each car's last accepted fix
        self._rejects: dict[str, int] = {}  # wake-up frames rejected in a row, per car
        self._state_at: dict[str, float] = {}  # monotonic time of each car's last accepted frame

    def _label(self, vid: str) -> str:
        """"car 1", "car 2": tells cars apart in logs without their vehicle id."""
        return self._labels.setdefault(vid, f"car {len(self._labels) + 1}")

    async def _reverse_geocode(self, loc: dict, prev: dict) -> str | None:
        """CarLinko returns no address in some regions (TH); fall back to Nominatim.

        Only called when the position moved, so a parked car costs zero requests.
        """
        # ponytail: Nominatim public API (1 req/s policy); locate runs every 15 min at most
        if _same_place(loc, prev):
            return prev.get("address")
        try:
            async with async_get_clientsession(self.hass).get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"format": "jsonv2", "lat": str(loc["lat"]), "lon": str(loc["lng"]), "zoom": "17"},
                headers={"User-Agent": f"ha-carlinko/{DOMAIN}", "Accept-Language": self.hass.config.language},
                timeout=10,
            ) as resp:
                payload = await resp.json(content_type=None)
            return payload.get("display_name") or None
        except Exception as err:  # noqa: BLE001 - never let geocoding break a refresh
            _LOGGER.debug("reverse geocode failed: %s", err)
            return None

    def _device_sn(self, row: dict) -> str | None:
        return row.get("deviceId") or row.get("deviceSn")

    def _accept(self, vid: str, prev: dict | None, state: dict, *, count: bool = True) -> dict:
        """Judge a decoded frame (polled or pushed); a rejected wake-up frame keeps the previous state."""
        now = time.monotonic()
        if frame_ok(prev, state, now - self._state_at.get(vid, now), self._rejects.get(vid, 0)):
            self._rejects[vid] = 0
            # a repeated stale cloud frame must not restart the clock the next real frame is judged by
            if prev is None or state.get("raw") != prev.get("raw"):
                self._state_at[vid] = now
            return state
        if count:  # only the 60 s poll advances the escape; a push burst must not pass it in seconds
            self._rejects[vid] = self._rejects.get(vid, 0) + 1
        _LOGGER.debug("rejected wake-up frame for %s (%d in a row): %s", self._label(vid), self._rejects.get(vid, 0), state.get("raw"))
        return dict(prev)

    async def _async_update_data(self) -> dict[str, dict]:
        self._tick += 1
        locate_now = self._tick % LOCATE_EVERY == 1

        try:
            vehicles = await self.api.get_vehicles()
            data: dict[str, dict] = {}
            for row in vehicles:
                vid_raw = row.get("vehicleId")
                if not vid_raw:
                    raise UpdateFailed("vehicle row without vehicleId")
                vid = str(vid_raw)
                state = await self.api.get_state(vid_raw, caps(row)["tpms_scale"])
                prev_state = ((self.data or {}).get(vid) or {}).get("state")
                state = self._accept(vid, prev_state, state)
                try:
                    state["online"] = await self.api.is_online(vid_raw)
                except CarlinkoError as err:
                    _LOGGER.debug("isOnline failed for %s: %s", self._label(vid), err)
                    state["online"] = None

                # only cars whose app has the slider; one GET per locate tick (and first refresh), else carry the last value
                prev_soc = ((self.data or {}).get(vid, {}).get("state") or {}).get("target_soc")
                state["target_soc"] = prev_soc
                state["last_push"] = ((self.data or {}).get(vid, {}).get("state") or {}).get("last_push")
                if caps(row).get("soc_limit") and (locate_now or self.data is None):
                    try:
                        state["target_soc"] = await self.api.get_target_soc(vid_raw)
                    except CarlinkoError as err:
                        _LOGGER.debug("targetSoc failed for %s: %s", self._label(vid), err)

                notices = (self.data or {}).get(vid, {}).get("notices", [])
                if locate_now or self.data is None:
                    try:
                        notices = await self.api.get_notices(vid_raw)
                    except CarlinkoError as err:
                        _LOGGER.debug("notices failed for %s: %s", self._label(vid), err)
                state["last_charge"] = last_charge(notices)

                location = (self.data or {}).get(vid, {}).get("location")
                if locate_now:
                    sn = self._device_sn(row)
                    if sn:
                        try:
                            location = await self.api.locate(sn)
                        except CarlinkoError as err:
                            _LOGGER.debug("locate failed for %s: %s", self._label(vid), err)
                        else:
                            prev = (self.data or {}).get(vid, {}).get("location")
                            now = time.monotonic()
                            fixed = fix_location(prev, location, now - self._fix_at.get(vid, now))
                            if fixed is None:
                                _LOGGER.debug("dropped shifted location for %s: %s", self._label(vid), location)
                                location = prev
                            else:
                                location = fixed
                                # restart on every accepted fix, repeats included: holding the clock while
                                # parked would let a shifted fix pass the distance check after a few hours
                                self._fix_at[vid] = now
                                if not location.get("address"):
                                    location["address"] = await self._reverse_geocode(location, prev or {})

                data[vid] = {"vehicle": row, "state": state, "location": location, "notices": notices}
        except CarlinkoAuthError as err:
            raise ConfigEntryAuthFailed from err
        except CarlinkoError as err:
            raise UpdateFailed(str(err)) from err

        if self.api.token != self.config_entry.data.get(CONF_TOKEN):
            self.hass.config_entries.async_update_entry(
                self.config_entry, data={**self.config_entry.data, CONF_TOKEN: self.api.token}
            )

        return data

    def _on_push(self, vid: str, blob: str) -> None:
        """Apply an unprompted state push between polls (runs on the event loop)."""
        entry = (self.data or {}).get(vid)
        if not entry:
            return
        cur = entry["state"]
        try:
            state = merge_push(cur, blob, caps(entry["vehicle"])["tpms_scale"])
        except CarlinkoError as err:
            _LOGGER.debug("bad push for %s: %s", self._label(vid), err)
            return
        # shortcut: a push landing mid-poll is overwritten by that poll's older frame; fix if users see flicker
        state = self._accept(vid, cur, state, count=False)
        state["last_push"] = dt_util.utcnow()
        entry["state"] = state
        self.async_update_listeners()

    def start_push(self) -> None:
        """Open one WebSocket per vehicle; HA cancels the tasks on unload."""
        if self.push_enabled:
            return
        self.push_enabled = True
        for vid, entry in self.data.items():
            sn = self._device_sn(entry["vehicle"])
            if sn:
                self.config_entry.async_create_background_task(
                    self.hass,
                    PushSocket(self.api, vid, sn, partial(self._on_push, vid), label=self._label(vid)).run(),
                    f"carlinko push {self._label(vid)}",
                )

    # ponytail: fixed 60 s poll / locate every 15th tick; make it an option if users hit rate limits
    async def send(self, vehicle_id: str, opcode: str) -> None:
        """Send a remote-control opcode to a vehicle, then refresh."""
        row = self.data[vehicle_id]["vehicle"]
        sn = self._device_sn(row)
        if not sn:
            raise HomeAssistantError("vehicle has no deviceId/deviceSn")
        try:
            result = await self.api.remote_control(vehicle_id, sn, opcode, row.get("vin"))
        except CarlinkoPermissionError as err:
            self.permissions.denied(self._label(vehicle_id), err.outcome)
            raise HomeAssistantError(str(err)) from err
        except CarlinkoError as err:
            raise HomeAssistantError(str(err)) from err
        self.permissions.record_result(self._label(vehicle_id), result)
        await asyncio.sleep(5)
        await self.async_request_refresh()

    async def set_charge_limit(self, vehicle_id: str, value: int) -> None:
        """Set the charge limit (80/90/100); the cloud read is 15 min apart, so update optimistically."""
        try:
            await self.api.set_target_soc(vehicle_id, value)
        except CarlinkoError as err:
            raise HomeAssistantError(str(err)) from err
        self.data[vehicle_id]["state"]["target_soc"] = value
        self.async_update_listeners()


def _same_place(a: dict, b: dict) -> bool:
    """Same coordinates, comparing as floats: the cloud sends strings, a repaired fix floats."""
    if (a.get("lat"), a.get("lng")) == (b.get("lat"), b.get("lng")):
        return True  # includes a fix with no coordinates (None), which must not geocode
    try:
        return (float(a["lat"]), float(a["lng"])) == (float(b["lat"]), float(b["lng"]))
    except (KeyError, TypeError, ValueError):
        return False
