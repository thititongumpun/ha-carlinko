"""CarLinko cloud API client.

HA-free (stdlib + aiohttp + cryptography, all shipped with HA core) so the tests and ``tools/cli.py`` run without
Home Assistant installed.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import (
    API_HOST,
    API_VERSION,
    CODE_OK,
    DEFAULT_REGION,
    OP_AC_TEMP,
    OP_INIT,
    SIGN_KEY,
    STALE_TOKEN_CODES,
    USER_AGENT,
    WS_FALLBACK,
    WS_PUSH_MSG,
)

_LOGGER = logging.getLogger(__name__)


class CarlinkoError(Exception):
    """Any non-``0000`` API envelope or transport failure."""

    def __init__(self, msg: str, code: str | None = None) -> None:
        super().__init__(msg)
        self.msg = msg
        self.code = code


NO_PERMISSION = "no operation permission (0x44): the car has not authorised this command"


class ControlResult(StrEnum):
    """Only a matching 00 reply confirms that a control succeeded."""

    UNCONFIRMED = "unconfirmed"
    CONFIRMED = "confirmed"
    RECOVERED = "recovered_after_login"


class CarlinkoPermissionError(CarlinkoError):
    """A vehicle 0x44 that automatic login could not resolve."""

    def __init__(self, opcode: str, outcome: str) -> None:
        detail = {
            "fresh_session": "the session is fresh",
            "retry_denied": "a fresh login did not help",
            "login_limited": "automatic login limit reached, try again later",
            "login_failed": "automatic login failed",
        }[outcome]
        super().__init__(f"{opcode}: {NO_PERMISSION} ({detail})")
        self.outcome = outcome


# CarLinko disabled one account for repeated logins in Nov 2026 (openlinko README)
LOGIN_CAP = 6  # automatic logins allowed per rolling window
LOGIN_WINDOW_S = 3600

CHARGE_LIMITS = (80, 90, 100)  # the app's only slider stops; others are untested server-side


def target_soc(data: Any) -> int | None:
    """targetSoc from a terminalNoticeConfig reply; None when absent or off-scale."""
    v = data.get("targetSoc") if isinstance(data, dict) else None
    return v if isinstance(v, int) and v in CHARGE_LIMITS else None


def notice_time(s: Any) -> datetime | None:
    """CarLinko notice ``createdTime`` ("YYYY-MM-DD HH:MM:SS", UTC); None when unparseable."""
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def charge_notice(text: Any) -> tuple[str, float] | None:
    """("start" | "complete", soc %) for a charging notice, else None."""
    if not isinstance(text, str):
        return None
    pct = re.findall(r"(\d+(?:\.\d+)?)\s*%", text)
    if not pct:
        return None
    low = text.lower()
    # shortcut: English wording guessed (app language follows the account), adjust when an English-account notice is seen
    if "ชาร์จเสร็จ" in text or ("charg" in low and any(w in low for w in ("complet", "finish", "full"))):
        return "complete", float(pct[-1])
    if "เริ่มชาร์จ" in text or ("charg" in low and "start" in low):
        return "start", float(pct[-1])
    return None


def last_charge(notices: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Latest charging session from vehicle notices (newest first); None without charging notices."""
    found = [(t, c, n) for n in notices if (c := (charge_notice(n.get("title")) or charge_notice(n.get("contents"))))
             and (t := notice_time(n.get("createdTime")))]
    if not found:
        return None
    iso = lambda t: t.isoformat() if t else None  # noqa: E731
    end = found[0] if found[0][1][0] == "complete" else None
    start = next((f for f in found[1 if end else 0:] if f[1][0] == "start"), None)
    return {
        "end_soc": end[1][1] if end else None,
        "ended_at": iso(end[0]) if end else None,
        "start_soc": start[1][1] if start else None,
        "started_at": iso(start[0]) if start else None,
    }


class CarlinkoAuthError(CarlinkoError):
    """Credentials rejected or no token returned."""


def sign(params: dict, ts: str) -> str:
    """base64(HMAC-SHA256(SIGN_KEY, jsonEncode(sortByKeyAsc({**params, timestamp})))).

    Must match the Dart client byte-for-byte: ``None`` -> ``""``, everything
    stringified, keys sorted, no separator whitespace, non-ASCII left as-is.
    """
    m = {k: ("" if v is None else str(v)) for k, v in {**params, "timestamp": ts}.items()}
    msg = json.dumps(dict(sorted(m.items())), separators=(",", ":"), ensure_ascii=False).encode()
    return base64.b64encode(hmac.new(SIGN_KEY, msg, hashlib.sha256).digest()).decode()


_TYRES = ("fl", "fr", "rl", "rr")
# Fallback raw-byte -> kPa factor when the model's config has no formula; C5-confirmed.
TPMS_SCALE = 1.375
# b67 while the A/C runs; b75-78 per-wheel indirect-TPMS state (jebentancour blob.py)
_AC_LEVELS = {0: "low", 2: "high"}
_TYRE_STATES = {0: "normal", 1: "insufficient", 2: "incompatible", 3: "normal",
                4: "under_inflated", 5: "normal", 6: "normal", 7: "normal"}

# Seat comfort levels, one byte each (0 = off, 1-3 = level). Offsets from the
# ha-carlinko project's live capture; 35 and 40 are skipped there too.
_SEATS = {
    "seat_heat_l": 32,
    "seat_heat_r": 33,
    "seat_heat_lr": 34,
    "seat_heat_rr": 36,
    "seat_vent_l": 37,
    "seat_vent_r": 38,
    "seat_vent_lr": 39,
    "seat_vent_rr": 41,
}

_BLOB_KEYS = (
    "doors",
    "unlocked",
    "trunk",
    "hv_state",
    "windows",
    "sunroof",
    "volt12",
    "speed",
    "odometer",
    "ac_on",
    "ac_temp",
    "ac_temp_half",
    "battery_pct",
    "range_km",
    "consumption",
    "charge_mode",
    "charge_state",
    "charge_remain_min",
    "charge_power_kw",
    "wltc_range",
    "fuel_pct",
    "fuel_range",
    "fuel_consumption",
    "windshield_heat",
    "steer_heat",
    "ac_compressor",
    "engine_rpm",
    "defrost_front",
    "air_purifier",
    "ac_level",
    "sunshade",
    "rear_defog",
) + tuple(f"tyre_{pos}_{m}" for m in ("pressure", "temp", "state") for pos in _TYRES) + tuple(_SEATS)


def parse_blob(hex_str: str, tpms_scale: float = TPMS_SCALE) -> dict[str, Any]:
    """Decode the telemetry blob (73 bytes, 79 on newer T-Boxes). All 52 keys always present.

    A short/odd blob yields ``None`` for the fields it cannot reach; only a
    non-hex string is an error (that is a protocol violation, not a short read).
    """
    try:
        b = bytes.fromhex(hex_str or "")
    except ValueError as err:
        raise CarlinkoError(f"invalid telemetry hex: {err}") from err

    n = len(b)

    def u8(i: int) -> int | None:
        return b[i] if i < n else None

    def u16(i: int) -> int | None:
        return (b[i] << 8) | b[i + 1] if i + 1 < n else None

    def u24(i: int) -> int | None:
        return (b[i] << 16) | (b[i + 1] << 8) | b[i + 2] if i + 2 < n else None

    def scale(v: int | None, f: float, digits: int) -> float | None:
        return None if v is None else round(v * f, digits)

    out: dict[str, Any] = dict.fromkeys(_BLOB_KEYS)

    out["doors"] = u8(2)
    out["unlocked"] = u8(3)
    out["trunk"] = u8(4)
    out["hv_state"] = u8(5)
    out["windows"] = u8(8)
    out["sunroof"] = u8(9)
    out["volt12"] = scale(u16(12), 0.01, 2)
    out["speed"] = scale(u16(14), 1 / 16, 1)
    out["odometer"] = u24(18)
    # b23: 0 = A/C off. Observed 2026-09-11: b23 == 0 while the app showed off,
    # so the earlier "inverted" reading was wrong. Values above 1 are unconfirmed.
    ac = u8(23)
    out["ac_on"] = None if ac is None else ac != 0
    # b24: C5 reports plain °C; J5/Tiggo report 0x80 + 2 × °C (half degrees, issue #2)
    # only 0x9F-0xBD (15.5-30.5 °C) counts as half-degree; other high bytes (0xFF) are no reading.
    # The C5 has been seen with plain 41 here, so plain values are not range-checked.
    t = u8(24)
    out["ac_temp_half"] = t is not None and 0x9F <= t <= 0xBD
    out["ac_temp"] = (t - 0x80) / 2 if out["ac_temp_half"] else None if t is None or t >= 0x80 else t
    out["battery_pct"] = u8(28)
    out["range_km"] = u16(29)
    # 12 bits in b54-55; high nibble 1 = regen, minus 100 (jebentancour blob.py:194-198)
    cv = u16(54)
    out["consumption"] = (
        None if cv is None else round((cv & 0x0FFF) * 0.1 - (100 if cv >> 12 == 1 else 0), 1)
    )
    out["charge_mode"] = u8(56)
    state = u8(57)
    out["charge_state"] = state

    remain = u16(58)
    out["charge_remain_min"] = None if remain is None or remain >= 0x3FE else remain

    # The b62-63 pair carries regen power while not charging, so it is only
    # meaningful once the car reports an actual charge state.
    power = u16(62)
    out["charge_power_kw"] = scale(power, 0.1, 1) if state not in (None, 0) else None

    out["wltc_range"] = u16(68)

    # PHEV only, all 0 on a BEV. Offsets from elad-bar/ha-carlinko's Tiggo 8 PHEV
    # captures: b21 tank %, b53 L/100 km x0.1, b70-71 fuel range (dash-matched).
    out["fuel_pct"] = u8(21)
    out["fuel_consumption"] = scale(u8(53), 0.1, 1)
    out["fuel_range"] = u16(70)

    # ponytail: seat/heat offsets are another project's capture, not confirmed on
    # this car. Gated on vehicleControlConfig, so an unequipped car shows nothing.
    for key, off in _SEATS.items():
        out[key] = u8(off)
    ws = u8(64)
    out["windshield_heat"] = None if ws is None else ws != 0
    sh = u8(65)
    out["steer_heat"] = None if sh is None else sh != 0

    def flag(i: int) -> bool | None:
        v = u8(i)
        return None if v is None else v != 0

    # ponytail: offsets from jebentancour blob.py, unconfirmed on this car; b73+ only on long blobs
    out["engine_rpm"] = u16(16)
    out["ac_compressor"] = flag(26)
    out["defrost_front"] = flag(42)
    out["air_purifier"] = flag(66)
    out["ac_level"] = _AC_LEVELS.get(u8(67)) if out["ac_on"] else None  # meaningless with the A/C off
    out["sunshade"] = flag(73)
    out["rear_defog"] = flag(74)
    for i, pos in enumerate(_TYRES):
        out[f"tyre_{pos}_state"] = _TYRE_STATES.get(u8(75 + i))

    # TPMS, order FL, FR, RL, RR: b44-47 pressure, b48-51 temperature.
    # kPa = raw * tpms_scale, per model from vehicleControlConfig (C5 1.373:
    # 199/201 -> 39.6/40.0 psi, app shows 40; Tiggo 8 PHEV 1.779, issue #3).
    # degC = raw * 0.5 - 25 (confirmed: 109/107 -> 29.5/28.5, app shows 30/29).
    # 0x00/0xFF mean "no reading" (a parked sample reports 0xFF on all eight).
    for i, pos in enumerate(_TYRES):
        kpa = u8(44 + i)
        out[f"tyre_{pos}_pressure"] = None if kpa in (None, 0, 0xFF) else round(kpa * tpms_scale, 1)
        temp = u8(48 + i)
        out[f"tyre_{pos}_temp"] = None if temp in (None, 0, 0xFF) else temp * 0.5 - 25

    return out


MAX_SPEED_KMH = 250
ODOMETER_MARGIN_KM = 50


def frame_ok(prev: dict | None, new: dict, elapsed_s: float, rejects: int) -> bool:
    """False for a wake-up frame (a real reading dropped to 0, or an impossible odometer)."""
    if prev is None or rejects >= 3:  # 3 in a row: the baseline was the bad one, don't freeze the car
        return True
    for k in ("battery_pct", "range_km", "wltc_range"):
        if prev.get(k) and new.get(k) == 0:
            return False
    old, odo = prev.get("odometer"), new.get("odometer")
    if old and odo is not None:  # a 0 baseline (wake-up frame) never judges; a drop to 0 still fails
        if odo < old or odo > old + MAX_SPEED_KMH * max(elapsed_s, 0) / 3600 + ODOMETER_MARGIN_KM:
            return False
    return True


# vehicleControlConfig -> our capability names. The cloud publishes this per
# model, so gating on it keeps a sunroof entity off a car with no sunroof.
_CAP_FLAGS = {
    "lock": "Lock",
    "find": "Search",
    "charging": "ChargingManagement",
    "windshield_heat": "FrontWindshieldHeater",
    "steer_heat": "SteeringWheelHeater",
    "windows_open": "WindowsOpen",
    "windows_close": "WindowsClose",
    "windows_vent": "WindowsVent",
    "sunroof": "Sunroof",
    "sunroof_tilt": "SunroofTilting",
    "engine": "Engine",
    "sunshade": "sunroofSunshade",
    "soc_limit": "socUpperLimit",  # the app shows the charge-limit slider
}

_CAP_AC_FLAGS = {
    "ac": "Switch",
    "set_temp": "SetTemperature",
    "quick_cool": "RapidCool",
    "quick_heat": "RapidHeat",
    "defog": "Defogging",
    "purify": "AirPurification",
    "rear_defog": "rearWindowDefog",
    "ac_level": "HighLowGear",
}

# Seat key -> (enable flag, per-level list). Rear left and right share a flag.
_CAP_SEATS = {
    "seat_heat_l": ("DriverHeater", "LeftHeaterList"),
    "seat_vent_l": ("DriverVent", "LeftVentList"),
    "seat_heat_r": ("AssistantHeater", "RightHeaterList"),
    "seat_vent_r": ("AssistantVent", "RightVentList"),
    "seat_heat_lr": ("RearHeater", "RearHeaterList"),
    "seat_vent_lr": ("RearVent", "RearVentList"),
    "seat_heat_rr": ("RearHeater", "RearHeaterList"),
    "seat_vent_rr": ("RearVent", "RearVentList"),
}


def _seat_levels(ac: dict[str, Any], flag: str, list_key: str) -> int:
    """Highest enabled seat level, 0 when the car does not have that seat."""
    if not ac.get(flag):
        return 0
    levels = ac.get(list_key)
    if levels is None:
        return 3  # flag set but no list: the usual off/L1/L2/L3
    if not isinstance(levels, list):
        return 0
    return max((i + 1 for i, on in enumerate(levels[:3]) if on), default=0)


def caps(row: dict[str, Any]) -> dict[str, Any]:
    """What this model supports, from /user/vehicle's vehicleControlConfig.

    Booleans for on/off features; seat keys hold the number of levels, 0 when
    absent. A missing or unparseable config yields all-false, which hides the
    optional entities rather than creating dead ones.
    """
    cfg = row.get("vehicleControlConfig")
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except ValueError:
            cfg = None
    if not isinstance(cfg, dict):
        cfg = {}
    ac = cfg.get("A/C")
    if not isinstance(ac, dict):
        ac = {}

    out: dict[str, Any] = {k: bool(cfg.get(src)) for k, src in _CAP_FLAGS.items()}
    out.update({k: bool(ac.get(src)) for k, src in _CAP_AC_FLAGS.items()})
    out.update({k: _seat_levels(ac, *v) for k, v in _CAP_SEATS.items()})
    # An OMODA C5 reports PowerLiftgate but not Trunk; either means "it opens".
    out["liftgate"] = bool(cfg.get("PowerLiftgate") or cfg.get("Trunk"))
    out["phev"] = bool(cfg.get("fuelConsumption"))
    try:  # 1 direct (default), 2 indirect: per-wheel state only, 3 none
        out["tpms_indirect"] = int(cfg.get("tirePressureType") or 1) == 2
    except (TypeError, ValueError):
        out["tpms_indirect"] = False
    out["tpms_scale"] = _tpms_scale(cfg, str(row.get("model") or ""))
    return out


def _tpms_scale(cfg: dict[str, Any], model: str) -> float:
    """Raw tyre byte -> kPa factor from the model's "data * 1.373" formula."""
    # Tiggo 7/8 PHEV ("CSH" in MY/ID): owner-confirmed 1.779 (issue #3,
    # elad-bar #1/#3). Wins over the config, which did not fix it in v0.0.24.
    if re.search(r"tiggo.*\b(phev|csh)\b", model, re.IGNORECASE):
        return 1.779
    for key in ("appKpaFormula", "webTirePressureFormula"):
        m = re.fullmatch(r"\s*data\s*\*\s*([0-9.]+)\s*", str(cfg.get(key) or ""))
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return TPMS_SCALE


def charge_target(state: dict[str, Any], battery_kwh: float) -> float | None:
    """Infer the SoC limit set in the car from its own remaining-time estimate.

    ``charge_remain_min`` is the BMS figure and already accounts for the target,
    so target = now + the energy still to be delivered. None unless charging.
    """
    pct = state["battery_pct"]
    kw = state["charge_power_kw"]
    mins = state["charge_remain_min"]
    if state["charge_state"] != 1 or not kw or pct is None or mins is None or not battery_kwh:
        return None
    # ponytail: linear pack model; the car tapers and pads above ~90 %, so a true
    # 100 % reads 95-105. Fit a taper curve from logged sessions if it ever matters.
    return round(pct + kw * mins / 60 / battery_kwh * 100, 1)


METER_MAX_GAP_S = 600  # about ten missed polls; a longer hole is left out, not guessed


class ChargeMeter:
    """kWh put into the car: charging power integrated over the frames it sends.

    Time runs between frames that differ. A sleeping T-Box makes the cloud repeat its last
    frame, possibly for hours and possibly one that says "charging"; a repeat adds nothing.
    """

    def __init__(self) -> None:
        self.kwh = 0.0
        self._last: tuple[Any, float, float] | None = None  # raw frame, time, kW

    def update(self, state: dict[str, Any], now: float) -> None:
        """Count one decoded frame; now is monotonic seconds."""
        raw = state.get("raw")
        if self._last and raw == self._last[0]:
            return
        # only state 1: after "complete" or "stopped" the same bytes can carry regen power
        kw = (state["charge_power_kw"] or 0.0) if state["charge_state"] == 1 else 0.0
        if self._last and 0 < (dt := now - self._last[1]) <= METER_MAX_GAP_S:
            self.kwh += (self._last[2] + kw) / 2 * dt / 3600
        self._last = (raw, now, kw)


_CONTROL_KEY_PREFIX = bytes.fromhex("A0F47CB6677BE6A3")

# Car-side refusal codes (RESULT byte) for every 74xx command, from jebentancour const.py;
# 44 is handled first as NO_PERMISSION.
_REFUSALS = {
    "04": "not supported by this car",
    "21": "a door is open",
    "22": "a door is unlocked",
    "23": "vehicle is started",
    "25": "cannot lock while the vehicle is on",
    "2A": "vehicle in motion",
    "2B": "the bonnet is open",
    "35": "the trunk is ajar",
    "4D": "vehicle in maintenance mode",
    "66": "car control system error",
    "75": "firmware update in progress",
    "91": "driver is seated",
    "92": "A/C temperature not set",
    "93": "vehicle not in remote mode",
    "94": "high-voltage fault",
    "95": "battery too low",
    "96": "key detected inside the car",
    "97": "the trunk is open",
    "98": "VIN mismatch",
    "99": "T-Box authentication failed",
    "9A": "not in P",
    "9B": "hazard lights are on",
    "9C": "vehicle fault",
    "9D": "high-voltage fault",
    "9E": "state of charge too low",
    "9F": "vehicle is unlocked",
    "A0": "battery abnormal",
    "A1": "vehicle fault",
    "A2": "engine not off",
    "A3": "remote start limit reached",
    "A4": "remote start limit reached",
    "A5": "vehicle fault",
    "A6": "oil level low",
    "A7": "temperature too high",
    "A8": "battery low",
    "A9": "not in P",
    "AB": "not charging",
    "AC": "fast charging stopped",
    "B0": "child presence detected",
}


def encrypt_control(opcode: str, vin: str, user_id: str, rand: bytes | None = None) -> str:
    """AES-wrap a 74xxyy opcode the way app 1.14.10 does; T-Box fw >= 2.3.1_051A01R
    rejects plain frames with ``__7404``. Scheme reversed by GodrezJr2/openlinko:
    data = "66" + rnd + AES-128-ECB(key=A0F47CB6677BE6A3+rnd, zero-pad(op+VIN+uid)).
    """
    frame = bytes.fromhex(opcode) + vin.encode() + user_id.encode()
    frame += b"\x00" * (-len(frame) % 16)
    rnd = rand if rand is not None else os.urandom(8)
    enc = Cipher(algorithms.AES(_CONTROL_KEY_PREFIX + rnd), modes.ECB()).encryptor()  # noqa: S305 - the T-Box's protocol, not our choice
    return "66" + rnd.hex() + (enc.update(frame) + enc.finalize()).hex()


def _reply_tail(reply: str) -> str:
    """The car's part of a control reply, without the ``<deviceSn>__`` prefix."""
    return reply.split("__")[-1].upper()


def _frame_rejected(opcode: str, reply: str) -> bool:
    """Bare ``74RR`` reply: the T-Box could not read the frame, nothing actuated."""
    tail = _reply_tail(reply)
    return opcode.upper().startswith("74") and tail.startswith("74") and len(tail) == 4


def ac_temp_opcode(celsius: float, half: bool) -> str:
    """7411 + the target in the car's own byte-24 format: plain °C, or 0x80 + 2 × °C."""
    return f"{OP_AC_TEMP}{0x80 + round(celsius * 2) if half else round(celsius):02X}"


FRESH_TOKEN_S = 3600  # avoid repeated automatic logins on a recent session


def control_verdict(opcode: str, reply: str) -> tuple[bool, str | None]:
    """(done, reason) from a ``<deviceSn>__74<CMD><STATE><RESULT>`` reply; RESULT 00 = done.

    HTTP code 0000 only means the cloud reached the T-Box; this is the car's answer.
    """
    op, tail = opcode.upper(), _reply_tail(reply)
    if _frame_rejected(op, reply):
        return False, f"car control system error (0x{tail[2:]}), command frame rejected"
    if len(op) != 6 or not tail.startswith(op) or len(tail) < 8:
        return True, None  # no verdict in the reply; nothing to judge
    res = tail[6:8]
    if res == "00":
        return True, None
    if res == "44":
        return False, NO_PERMISSION
    reason = _REFUSALS.get(res)
    return False, reason or f"car refused (code 0x{res})"


# The cloud sometimes drops a digit before the decimal point (openlinko logger.py _loc_shift_fix/_loc_gate).
LOC_REPAIR_KM = 500  # only repair jumps this long, so a real drive near lat 0 / lng 0 is never "repaired"
LOC_VMAX_KMH = 200
LOC_SLACK_KM = 2.0
_LOC_SHIFTS = ((0, 10), (0, 100), (1, 10), (1, 100))  # (lat=0 / lng=1, multiplier)


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Haversine distance in km."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def _shifted(p: tuple[float, float]):
    """`p` with each coordinate x10 / x100, skipping results off the globe."""
    for i, k in _LOC_SHIFTS:
        q = list(p)
        q[i] = round(q[i] * k, 6)
        if abs(q[0]) <= 90 and abs(q[1]) <= 180:
            yield q[0], q[1]


def fix_location(prev: dict | None, loc: dict, elapsed_s: float) -> dict | None:
    """Repair a fix with a shifted decimal point, or None to drop it and keep `prev`.

    `elapsed_s` is the time since the last accepted fix, so repeated drops widen the
    allowance and the location cannot freeze forever.
    """
    if prev is None:
        # shortcut: a first fix is not checked (openlinko re-reads it 45 s later); a shifted one heals on the next real fix via the prev-shift check below
        return loc
    try:
        a = (float(prev.get("lat")), float(prev.get("lng")))
        p = (float(loc.get("lat")), float(loc.get("lng")))
    except (TypeError, ValueError):
        return loc
    d = _km(a, p)
    allow = LOC_VMAX_KMH * max(elapsed_s, 0) / 3600 + LOC_SLACK_KM
    if d > LOC_REPAIR_KM:
        cands = [(dq, q) for q in _shifted(p) if (dq := _km(a, q)) <= allow and dq * 10 < d]
        if cands:
            q = min(cands)[1]
            # the cloud's address was geocoded from the wrong place
            return {**loc, "lat": q[0], "lng": q[1], "address": None}
    if any((dq := _km(q, p)) <= allow and dq * 10 < d for q in _shifted(a)):
        return loc  # prev was the shifted one (e.g. an unchecked first fix): accept the real fix
    if (abs(p[1]) <= 18 or abs(p[0]) <= 9) and d > allow:  # the bands a shifted value falls into
        return None
    return loc


# frame_ok reads up to wltc_range (b68-69): a shorter push would blank the car, not update it
PUSH_BLOB_MIN_HEX = 70 * 2


def push_blob(text: str) -> str | None:
    """Hex blob of an unprompted WebSocket push, else None."""
    try:
        msg = json.loads(text)
    except ValueError:
        return None
    if not isinstance(msg, dict) or msg.get("action") != 6 or msg.get("msg") != WS_PUSH_MSG:
        return None
    data = msg.get("data")
    return data if isinstance(data, str) and len(data) >= PUSH_BLOB_MIN_HEX else None


def merge_push(prev: dict | None, blob: str, tpms_scale: float) -> dict:
    """Pushed blob over the last state; poll-only fields carry over."""
    state = parse_blob(blob, tpms_scale)
    state["raw"] = blob
    for key in ("online", "target_soc", "last_charge", "last_push"):
        state[key] = (prev or {}).get(key)
    return state


def no_ids(text: object) -> str:
    """Text safe to log: URLs lose path and query, and a request path loses its trailing id."""
    text = re.sub(r"((?:http|ws)s?://[^/?#\s'\"]+)[^\s'\")]*", r"\1", str(text))
    return re.sub(r"^(/\S*/)[^/\s]*\d[^/\s]*$", r"\1…", text)


class CarlinkoApi:
    """Minimal async client for the endpoints this integration needs."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        account: str,
        password: str,
        region: str = DEFAULT_REGION,
        token: str | None = None,
    ) -> None:
        self._session = session
        self._account = account
        self._password = password
        self.region = (region or DEFAULT_REGION).lower()
        self.base = API_HOST.format(region=self.region)
        self.token = token
        self._token_at: float | None = None  # monotonic login time; None = age unknown (stored token)
        self.skew_ms = 0
        self._synced = False
        self._user_id = ""
        self._logins_at: list[float] = []  # monotonic times of automatic login attempts
        self._login_lock = asyncio.Lock()  # a poll and a command hitting a stale token log in once

    # --- plumbing -----------------------------------------------------

    def _ts(self) -> str:
        return str(int(time.time() * 1000) + self.skew_ms)

    def _headers(self, sign_params: dict, ts: str, *, auth: bool) -> dict[str, str]:
        headers = {
            "timestamp": ts,
            "signature": sign(sign_params, ts),
            "user-agent": USER_AGENT,
            "language": "en",
            "version": API_VERSION,
            "content-type": "application/json",
        }
        if auth and self.token:
            headers["token"] = self.token
        return headers

    async def _envelope(self, resp: aiohttp.ClientResponse) -> dict[str, Any]:
        try:
            payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as err:
            raise CarlinkoError(f"bad response ({resp.status}): {err}") from err
        if not isinstance(payload, dict):
            raise CarlinkoError(f"unexpected response: {payload!r}")
        return payload

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        body: dict | None = None,
        sign_params: dict,
        auth: bool = True,
        retry: bool = True,
    ) -> Any:
        if not self._synced:
            # ponytail: one-shot clock sync per process; re-sync on a timestamp-
            # rejection code if the server ever reports one
            try:
                await self._sync_clock()
            except CarlinkoError as err:
                _LOGGER.debug("clock sync failed, proceeding with skew 0: %s", err)
            else:
                self._synced = True
        ts = self._ts()
        if body is not None and "timestamp" in body:
            body["timestamp"] = ts  # body and header must carry the signed timestamp
        try:
            async with self._session.request(
                method,
                self.base + path,
                params=params,
                json=body,
                headers=self._headers(sign_params, ts, auth=auth),
            ) as resp:
                payload = await self._envelope(resp)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise CarlinkoError(f"request to {no_ids(path)} failed: {no_ids(err)}") from err

        code = str(payload.get("code"))
        _LOGGER.debug("%s %s -> %s %s", method, no_ids(path), code, payload.get("msg") or "")
        if code != CODE_OK:
            err = CarlinkoError(str(payload.get("msg") or code), code)
            if auth and retry and code in STALE_TOKEN_CODES:
                await self._relogin(err)
                return await self._request(
                    method,
                    path,
                    params=params,
                    body=body,
                    sign_params=sign_params,
                    auth=auth,
                    retry=False,
                )
            raise err
        return payload.get("data")

    async def _relogin(self, err: CarlinkoError) -> None:
        """Log in again unless LOGIN_CAP automatic logins ran this window; else raise err."""
        asked = time.monotonic()
        async with self._login_lock:
            if self._token_at is not None and self._token_at >= asked:
                return  # another caller logged in while this one waited
            now = time.monotonic()
            self._logins_at = [t for t in self._logins_at if now - t < LOGIN_WINDOW_S]
            if len(self._logins_at) >= LOGIN_CAP:
                _LOGGER.warning("automatic login cap (%d/h) reached, not logging in", LOGIN_CAP)
                raise err
            self._logins_at.append(now)  # before the attempt: a failed login still counts
            await self.login()

    async def _sync_clock(self) -> None:
        """Align our timestamps with the server; a skewed clock fails signing."""
        try:
            async with self._session.get(self.base + "/pub/timestamp") as resp:
                payload = await self._envelope(resp)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise CarlinkoError(f"timestamp sync failed: {err}") from err
        try:
            self.skew_ms = int(payload["data"]) - int(time.time() * 1000)
        except (KeyError, TypeError, ValueError):
            self.skew_ms = 0

    # --- endpoints ----------------------------------------------------

    async def login(self) -> str:
        await self._sync_clock()
        self._synced = True
        ts = self._ts()
        body = {
            "account": self._account,
            "password": self._password,
            "method": "PASSWORD",
            "appType": "APP",
            "osType": "ANDROID",
            "appName": "CarLinko",
            "appVersion": API_VERSION,
            "osVersion": "13",
            "language": "en",
            "timeZone": "Asia/Bangkok",
            "phoneBrand": "Google",
            "phoneModel": "Pixel 7 Pro",
            "md5": "",
            "verifyCode": "",
            "dateTime": ts,
            "timestamp": ts,
        }
        try:
            async with self._session.post(
                self.base + "/user/login",
                json=body,
                headers=self._headers(body, ts, auth=False),
            ) as resp:
                payload = await self._envelope(resp)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise CarlinkoError(f"login request failed: {err}") from err

        code = str(payload.get("code"))
        if code != CODE_OK:
            raise CarlinkoAuthError(str(payload.get("msg") or code), code)

        data = payload.get("data")
        token = data.get("token") if isinstance(data, dict) else data
        if not token:
            raise CarlinkoAuthError("login succeeded but no token returned", code)

        self.token = str(token)
        self._token_at = time.monotonic()
        return self.token

    async def get_vehicles(self) -> list[dict]:
        data = await self._request("GET", "/user/vehicle", sign_params={})
        return data if isinstance(data, list) else []

    async def get_state(self, vehicle_id: str, tpms_scale: float = TPMS_SCALE) -> dict[str, Any]:
        vid = str(vehicle_id)
        data = await self._request(
            "GET", f"/user/vehicle/state/{vid}", sign_params={"id": vid}
        )
        state = parse_blob(data if isinstance(data, str) else "", tpms_scale)
        state["raw"] = data
        return state

    async def is_online(self, vehicle_id: str) -> bool | None:
        vid = str(vehicle_id)
        data = await self._request(
            "GET", f"/user/vehicle/isOnline/{vid}", sign_params={"id": vid}
        )
        return data if isinstance(data, bool) else None

    async def get_target_soc(self, vehicle_id: str) -> int | None:
        vid = str(vehicle_id)
        data = await self._request(
            "GET",
            f"/user/device/manage/terminalNoticeConfig/{vid}",
            sign_params={"vehicleId": vid},
        )
        return target_soc(data)

    async def set_target_soc(self, vehicle_id: str, value: int) -> None:
        if value not in CHARGE_LIMITS:
            raise CarlinkoError(f"charge limit must be one of {CHARGE_LIMITS}, got {value!r}")
        # no "timestamp" in the body: the fork's live-confirmed contract signs exactly these two keys
        body = {"targetSoc": value, "vehicleId": str(vehicle_id)}
        await self._request("PUT", "/user/device/manage/targetSoc", body=body, sign_params=body)

    async def get_maintain(self, vehicle_id: str) -> list[dict[str, Any]]:
        """Dealer service records, newest first per the app; [] when none logged."""
        q = {"vehicleId": str(vehicle_id), "queryKey": "", "page": "1", "size": "20"}
        data = await self._request("GET", "/user/maintain/page", params=q, sign_params=q)
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

    async def get_notices(self, vehicle_id: str) -> list[dict[str, Any]]:
        """Vehicle notices (type 2), newest first; [] when none. Read-only, never marks as read."""
        q = {"page": "1", "size": "20", "type": "2", "vehicleId": str(vehicle_id)}
        data = await self._request("GET", "/user/notice/page", params=q, sign_params=q)
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

    async def get_maintain_details(self, maintain_id: str) -> dict[str, Any]:
        mid = str(maintain_id)
        data = await self._request(
            "GET", f"/user/maintain/details/{mid}", sign_params={"maintainId": mid}
        )
        return data if isinstance(data, dict) else {}

    async def locate(self, device_sn: str) -> dict[str, Any]:
        # showAddress is inverted: 0 returns the address, 1 returns null (openlinko docs/api-map.md)
        body = {"sn": str(device_sn), "showAddress": 0, "timestamp": self._ts()}
        data = await self._request(
            "POST", "/maps/deviceLocate", body=body, sign_params=body
        )
        data = data or {}
        return {
            "lat": data.get("lat"),
            "lng": data.get("lng"),
            "address": data.get("address"),
        }

    async def ws_url(self, device_sn: str) -> str:
        """Push endpoint; never logs in (retry=False), any failure gives the regional fallback."""
        try:
            url = await self._request(
                "GET", f"/netty/getConnect/2/{device_sn}", sign_params={}, retry=False
            )
        except CarlinkoError:
            url = None
        ws = None
        if isinstance(url, str):
            if url.startswith(("ws://", "wss://")):
                ws = url
            elif url.startswith(("http://", "https://")):
                ws = "ws" + url[4:]
        fallback = ws is None
        if fallback:
            ws = WS_FALLBACK.format(region=self.region)
        # scheme, host and port only: path or query could carry a secret
        parts = urlsplit(ws)
        _LOGGER.debug(
            "push endpoint %s://%s:%s (fallback=%s)", parts.scheme, parts.hostname, parts.port, fallback
        )
        return ws

    async def user_id(self) -> str:
        """Numeric account id; the encrypted control frame embeds it."""
        if not self._user_id:
            data = await self._request("GET", "/user/info", sign_params={})
            self._user_id = str((data or {}).get("id") or "") if isinstance(data, dict) else ""
        return self._user_id

    async def _post_control(self, vehicle_id: str, device_sn: str, data: str) -> str:
        body = {
            "vehicleId": str(vehicle_id),
            "deviceSn": str(device_sn),
            "data": data,
            "timeOut": 20,
            "timestamp": self._ts(),
        }
        reply = await self._request(
            "POST", "/user/vehicle/remoteControl", body=body, sign_params=body
        )
        return str(reply or "")

    async def remote_control(
        self, vehicle_id: str, device_sn: str, opcode: str, vin: str | None = None
    ) -> ControlResult:
        """Report confirmed success separately from replies with no verdict."""
        if opcode == OP_INIT or not opcode.upper().startswith("74"):
            reply = await self._post_control(vehicle_id, device_sn, opcode)
            _LOGGER.debug("control %s -> %s", opcode, _reply_tail(reply))
            return ControlResult.UNCONFIRMED
        # ponytail: init "77" mirrors the app; drop if live testing shows it is not required
        try:
            await self._post_control(vehicle_id, device_sn, OP_INIT)
        except CarlinkoError as err:
            _LOGGER.debug("control init 77 failed: %s", err)

        tries = [("plain", opcode)]
        try:
            uid = await self.user_id()
        except CarlinkoError as err:
            _LOGGER.debug("user id lookup failed, sending plain: %s", err)
            uid = ""
        if vin and uid:
            tries.insert(0, ("encrypted", encrypt_control(opcode, vin, uid)))
        else:
            _LOGGER.debug("no VIN (%s) or user id (%s), sending plain", bool(vin), bool(uid))

        retried = False
        for mode, data in tries:
            reply = await self._post_control(vehicle_id, device_sn, data)
            ok, reason = control_verdict(opcode, reply)
            _LOGGER.debug("control %s (%s) -> %s", opcode, mode, _reply_tail(reply))
            if reason == NO_PERMISSION:
                if retried:
                    raise CarlinkoPermissionError(opcode, "retry_denied")
                if self._token_at is not None and time.monotonic() - self._token_at < FRESH_TOKEN_S:
                    raise CarlinkoPermissionError(opcode, "fresh_session")
                # 0x44 means nothing actuated. Retry once, only after refreshing the login.
                _LOGGER.debug("0x44 on an old or restored session, trying one login")
                capped = CarlinkoPermissionError(opcode, "login_limited")
                try:
                    await self._relogin(capped)
                except CarlinkoError as err:
                    if err is capped:
                        raise
                    raise CarlinkoPermissionError(opcode, "login_failed") from err
                retried = True
                reply = await self._post_control(vehicle_id, device_sn, data)
                ok, reason = control_verdict(opcode, reply)
                _LOGGER.debug("control %s (%s, after login) -> %s", opcode, mode, _reply_tail(reply))
                if reason == NO_PERMISSION:
                    raise CarlinkoPermissionError(opcode, "retry_denied")
            if ok:
                if len(opcode) != 6 or not _reply_tail(reply).startswith(opcode.upper() + "00"):
                    return ControlResult.UNCONFIRMED
                return ControlResult.RECOVERED if retried else ControlResult.CONFIRMED
            if not _frame_rejected(opcode, reply):
                break  # the car read the frame and refused: resending could double it
        raise CarlinkoError(f"{opcode}: {reason}")
