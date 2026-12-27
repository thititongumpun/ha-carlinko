"""Offline checks for signing and blob decoding. No HA, no network."""

import asyncio
import logging
import base64
import hashlib
import hmac
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from carlinko.api import (
    CarlinkoApi,
    CarlinkoError,
    CarlinkoPermissionError,
    ChargeMeter,
    ControlResult,
    ac_temp_opcode,
    caps,
    charge_notice,
    charge_target,
    control_verdict,
    encrypt_control,
    fix_location,
    frame_ok,
    last_charge,
    merge_push,
    notice_time,
    parse_blob,
    push_blob,
    sign,
    target_soc,
)

# Sample from api-map.md: J5 EV parked/asleep, 73 bytes.
SAMPLE = (
    "77000000000200000000FF7F056800600000000372000101B80201003100F8B8"
    "000000000000000000000000FFFFFFFFFFFFFFFF00000071000003FF00000000"
    "000000FF00E000F802"
)


def _reference_sign(params, ts):
    """Independent re-implementation of the francoisj1 algorithm."""
    payload = {k: "" if v is None else str(v) for k, v in {**params, "timestamp": ts}.items()}
    ordered = {k: payload[k] for k in sorted(payload)}
    message = json.dumps(ordered, separators=(",", ":"), ensure_ascii=False).encode()
    return base64.b64encode(
        hmac.new(b"mYj3fzMpn77bir66", message, hashlib.sha256).digest()
    ).decode()


def test_sign_normalises_none_and_ints():
    ts = "1700000000000"
    assert sign({"a": None}, ts) == sign({"a": ""}, ts)
    assert sign({"a": 1}, ts) == sign({"a": "1"}, ts)


def test_sign_ignores_key_order():
    ts = "1700000000000"
    assert sign({"a": 1, "b": 2}, ts) == sign({"b": 2, "a": 1}, ts)


def test_sign_matches_reference():
    ts = "1700000000000"
    params = {"a": None, "b": 1}
    assert sign(params, ts) == _reference_sign(params, ts)


def test_parse_blob_sample():
    s = parse_blob(SAMPLE)
    assert s["hv_state"] == 2
    assert s["doors"] == 0
    assert s["unlocked"] == 0
    assert s["ac_on"] is True  # b23 == 1, nonzero means on
    assert s["charge_remain_min"] is None  # 0x3FF sentinel
    assert s["charge_power_kw"] is None  # idle
    assert s["tyre_fl_pressure"] is None  # 0xFF = no TPMS reading
    assert len(s) == 52


def test_parse_blob_short_is_lenient():
    s = parse_blob("7700")
    assert s["battery_pct"] is None
    assert len(s) == 52


def test_parse_blob_comfort_bytes():
    s = parse_blob(SAMPLE)
    assert s["seat_heat_l"] == 0  # b32
    assert s["seat_vent_rr"] == 0  # b41
    assert s["windshield_heat"] is False  # b64
    assert s["steer_heat"] is False  # b65
    assert parse_blob("7700")["seat_heat_l"] is None


def test_caps_defaults_to_nothing_supported():
    """No config, or a broken one, must hide the optional entities."""
    for row in ({}, {"vehicleControlConfig": "not json"}, {"vehicleControlConfig": 7}):
        c = caps(row)
        assert c["sunroof"] is False
        assert c["seat_heat_l"] == 0


def test_caps_reads_the_json_string_and_seat_levels():
    c = caps(
        {
            "vehicleControlConfig": json.dumps(
                {
                    "Lock": True,
                    "Sunroof": False,
                    "A/C": {
                        "Switch": True,
                        "DriverHeater": True,
                        "LeftHeaterList": [True, True, False],
                        "RearVent": True,  # flag with no list means three levels
                    },
                }
            )
        }
    )
    assert c["lock"] is True
    assert c["sunroof"] is False
    assert c["ac"] is True
    assert c["seat_heat_l"] == 2  # only L1 and L2 enabled
    assert c["seat_vent_l"] == 0  # DriverVent absent
    assert c["seat_vent_lr"] == c["seat_vent_rr"] == 3  # rear pair shares the flag


def test_parse_blob_rejects_non_hex():
    with pytest.raises(CarlinkoError):
        parse_blob("zzzz")


# Live blob: A/C off, all four tyres reading 40 psi in the app.
LIVE = (
    "77000000000000000000FF7F058300000000005262000101290201004B014129"
    "000000000000000000000000C7C9C7C96D6D6B6B000000880000000000000000"
    "000000000141000002"
)


def test_parse_blob_tyres():
    s = parse_blob(LIVE)
    # 199/201 raw * 1.375 kPa = 39.7/40.1 psi, both shown as 40 in the app.
    assert s["tyre_fl_pressure"] == 273.6
    assert s["tyre_fr_pressure"] == 276.4
    assert s["tyre_rl_pressure"] == 273.6
    assert s["tyre_rr_pressure"] == 276.4
    assert s["tyre_fl_temp"] == 29.5  # app shows 30
    assert s["tyre_rr_temp"] == 28.5  # app shows 29
    assert s["ac_on"] is True  # b23 == 1, nonzero means on


def test_charge_target_infers_the_soc_limit():
    # 82 %, 2.8 kW, 218 min on a car set to 100 %: 10.2 kWh to go over a 55 kWh pack.
    charging = {"charge_state": 1, "battery_pct": 82, "charge_power_kw": 2.8, "charge_remain_min": 218}
    assert charge_target(charging, 55) == 100.5
    assert charge_target({**charging, "charge_state": 2}, 55) is None
    assert charge_target({**charging, "charge_remain_min": None}, 55) is None
    assert charge_target({**charging, "charge_power_kw": 0}, 55) is None
    assert charge_target(parse_blob(SAMPLE), 55) is None  # idle blob, real key shape


# Trimmed from a live OMODA C5 EV (2026-09-11). Keeps the gating honest: this car
# has seat ventilation but no seat heating, and reports PowerLiftgate not Trunk.
C5_CONFIG = json.dumps(
    {
        "Lock": True,
        "Search": True,
        "ChargingManagement": True,
        "PowerLiftgate": True,
        "Trunk": False,
        "WindowsOpen": True,
        "WindowsClose": True,
        "WindowsVent": True,
        "Sunroof": True,
        "SunroofTilting": True,
        "Engine": False,
        "socUpperLimit": False,
        "FrontWindshieldHeater": False,
        "SteeringWheelHeater": False,
        "A/C": {
            "Switch": True,
            "RapidCool": True,
            "RapidHeat": True,
            "Defogging": True,
            "AirPurification": False,
            "DriverHeater": False,
            "LeftHeaterList": [False, False, False],
            "AssistantHeater": False,
            "RightHeaterList": [False, False, False],
            "DriverVent": True,
            "LeftVentList": [True, True, True],
            "AssistantVent": True,
            "RightVentList": [True, True, True],
            "RearHeater": False,
            "RearVent": False,
        },
    }
)


def test_caps_omoda_c5():
    c = caps({"vehicleControlConfig": C5_CONFIG})
    # Everything the integration already created must survive the gating.
    for key in ("lock", "find", "charging", "windows_open", "sunroof", "ac"):
        assert c[key] is True, key
    assert c["liftgate"] is True  # PowerLiftgate, even though Trunk is false
    assert c["quick_cool"] is c["quick_heat"] is c["defog"] is True
    # Not fitted on this car - these entities must not be created.
    assert c["purify"] is c["windshield_heat"] is c["steer_heat"] is False
    assert c["seat_vent_l"] == c["seat_vent_r"] == 3
    assert all(c[k] == 0 for k in ("seat_heat_l", "seat_heat_r", "seat_vent_lr", "seat_vent_rr"))


# HA picks the cover open/close button icons from device_class alone
# (frontend src/common/entity/cover_icon.ts): awning/door/gate/curtain get the
# horizontal pair, everything else gets up/down. Keep each cover on the side
# that matches how it actually moves.
HORIZONTAL_ARROW_CLASSES = {"awning", "door", "gate", "curtain"}


def test_cover_device_classes_match_their_motion():
    source = Path("custom_components/carlinko/cover.py").read_text()
    found = dict(
        re.findall(
            r'_attr_translation_key = "(\w+)"(?:\s*#[^\n]*\n)*\s*'
            r"_attr_device_class = CoverDeviceClass\.(\w+)",
            source,
        )
    )
    assert found == {"windows": "CURTAIN", "trunk": "SHUTTER", "sunroof": "CURTAIN"}
    # Car windows roll *down* to open, opposite of HA's vertical arrow-up = open
    # convention (#4), so use neutral horizontal arrows and keep the window icon.
    assert found["windows"].lower() in HORIZONTAL_ARROW_CLASSES
    assert "mdi:window-open" in source and "mdi:window-closed" in source
    # The tailgate lifts up to open: up/down arrows match.
    assert found["trunk"].lower() not in HORIZONTAL_ARROW_CLASSES
    # The sunroof panel slides rearward: horizontal arrows.
    assert found["sunroof"].lower() in HORIZONTAL_ARROW_CLASSES


def test_explicit_window_buttons_and_sensor_exist():
    buttons = Path("custom_components/carlinko/button.py").read_text()
    for key in ("open_windows", "close_windows", "vent_windows"):
        assert f'key="{key}"' in buttons
    sensors = Path("custom_components/carlinko/binary_sensor.py").read_text()
    assert 'key="windows_open"' in sensors
    for lang in ("strings.json", "translations/en.json", "translations/th.json"):
        data = json.loads((Path("custom_components/carlinko") / lang).read_text())
        assert "open_windows" in data["entity"]["button"]
        assert "close_windows" in data["entity"]["button"]
        assert "windows_open" in data["entity"]["binary_sensor"]


def test_encrypt_control_matches_app_captures():
    # plaintext<->ciphertext pairs captured from app 1.14.10 (GodrezJr2/openlinko)
    vin, uid = "MF7HD27B8TJ014064", "88504"
    for op, cap in [
        ("741001", "665b860f36237770bc9e20d41399792a5cfd304f234dbd081a007dc9cef3b81634465e4e5d2e470785"),
        ("741000", "66d605e8d5dfef0987565af8d5caf3d921d37a1d6be606fcb6400a930baa03acbf56180cf760cf2f26"),
    ]:
        assert encrypt_control(op, vin, uid, rand=bytes.fromhex(cap)[1:9]) == cap


def test_control_verdict():
    assert control_verdict("740100", "SN123__7404") == (False, "car control system error (0x04), command frame rejected")
    assert control_verdict("740100", "SN123__74010000") == (True, None)
    assert control_verdict("741001", "SN123__74100196")[1] == "key detected inside the car"
    assert "not authorised" in control_verdict("740100", "SN123__74010044")[1]
    assert control_verdict("740100", "SN123__74010021") == (False, "a door is open")   # non-A/C command now named
    assert control_verdict("740100", "SN123__74010096")[1] == "key detected inside the car"
    assert control_verdict("741001", "SN123__741001AB")[1] == "not charging"
    assert control_verdict("740100", "SN123__740100EE") == (False, "car refused (code 0xEE)")  # was 0xAB
    assert control_verdict("740100", "") == (True, None)  # no verdict to judge


class _FakeApi(CarlinkoApi):
    """remote_control() against scripted control replies; no network."""

    def __init__(self, replies):
        super().__init__(None, "a", "p")
        self.replies, self.sent, self.logins = list(replies), [], 0

    async def _post_control(self, vehicle_id, device_sn, data):
        self.sent.append(data)
        return "" if data == "77" else self.replies.pop(0)

    async def user_id(self):
        return ""  # no uid: plain frames only

    async def login(self):
        self.logins += 1
        self._token_at = __import__("time").monotonic()
        return "t"


@pytest.mark.parametrize("reply", ["", "unknown", "SN__74010100", "SN__740100"])
def test_no_positive_acknowledgement_does_not_clear_a_permission_alert(reply):
    api = _FakeApi([reply])
    assert asyncio.run(api.remote_control("1", "SN", "740100")) == ControlResult.UNCONFIRMED
    assert api.logins == 0


def test_0x44_on_old_token_logs_in_once_and_resends():
    api = _FakeApi(["SN__74010044", "SN__74010000"])
    assert asyncio.run(api.remote_control("1", "SN", "740100")) == ControlResult.RECOVERED
    assert api.logins == 1 and api.sent == ["77", "740100", "740100"]

    api = _FakeApi(["SN__74010044", "SN__74010044"])
    with pytest.raises(CarlinkoPermissionError, match="fresh login did not help") as exc:
        asyncio.run(api.remote_control("1", "SN", "740100"))
    assert exc.value.outcome == "retry_denied"
    assert api.logins == 1  # no second retry

    api = _FakeApi(["SN__74010044"])
    api._token_at = __import__("time").monotonic()  # just logged in: allow-list, no retry
    with pytest.raises(CarlinkoPermissionError, match="session is fresh") as exc:
        asyncio.run(api.remote_control("1", "SN", "740100"))
    assert exc.value.outcome == "fresh_session"
    assert api.logins == 0

    class _LoginFails(_FakeApi):
        async def login(self):
            raise CarlinkoError("login refused")

    api = _LoginFails(["SN__74010044"])  # a failed re-login keeps the car's 0x44 reason
    with pytest.raises(CarlinkoError, match="not authorised") as e:
        asyncio.run(api.remote_control("1", "SN", "740100"))
    assert isinstance(e.value, CarlinkoPermissionError) and e.value.outcome == "login_failed"
    assert "login limit" not in str(e.value)

    api = _FakeApi(["SN__740100EE"])  # other refusals never trigger a login
    with pytest.raises(CarlinkoError, match="0xEE"):
        asyncio.run(api.remote_control("1", "SN", "740100"))
    assert api.logins == 0


def _patch(blob: str, at: int, hex_bytes: str) -> str:
    b = bytearray.fromhex(blob)
    b[at : at + len(hex_bytes) // 2] = bytes.fromhex(hex_bytes)
    return b.hex()


def test_tpms_scale_comes_from_the_model_config():
    assert caps({})["tpms_scale"] == 1.375  # no formula: C5-confirmed fallback
    assert caps({"vehicleControlConfig": json.dumps({"appKpaFormula": "data * 1.779"})})["tpms_scale"] == 1.779
    assert caps({"vehicleControlConfig": json.dumps({"appKpaFormula": "eval(1)"})})["tpms_scale"] == 1.375
    for model in ("TIGGO 8 CSH", "Tiggo 7 PHEV", "TIGGO 8 PRO PHEV"):
        assert caps({"model": model, "vehicleControlConfig": json.dumps({"appKpaFormula": "data * 1.373"})})["tpms_scale"] == 1.779, model
    assert caps({"model": "OMODA C5 EV"})["tpms_scale"] == 1.375
    # Issue #3, Tiggo 8 CSH: raw 151 read 30 psi at 1.375; the app showed 39.
    s = parse_blob(_patch(LIVE, 44, "97"), 1.779)
    assert round(s["tyre_fl_pressure"] * 0.145038) == 39


def test_parse_blob_phev_fuel():
    # elad-bar Tiggo 8 PHEV capture: tank 58 %, 0.8 L/100 km, fuel range 652 km.
    blob = _patch(_patch(_patch(LIVE, 21, "3A"), 53, "08"), 70, "028C")
    s = parse_blob(blob)
    assert (s["fuel_pct"], s["fuel_consumption"], s["fuel_range"]) == (58, 0.8, 652)
    assert parse_blob(SAMPLE)["fuel_pct"] == 0  # BEV
    assert caps({"vehicleControlConfig": json.dumps({"fuelConsumption": True})})["phev"] is True
    assert caps({"vehicleControlConfig": C5_CONFIG})["phev"] is False


def test_ac_temp_plain_and_half_degree():
    s = parse_blob(_patch(LIVE, 24, "18"))  # C5: plain °C
    assert (s["ac_temp"], s["ac_temp_half"]) == (24, False)
    s = parse_blob(_patch(LIVE, 24, "AC"))  # J5/Tiggo: 0x80 + 2 x 22.0 (issue #2)
    assert (s["ac_temp"], s["ac_temp_half"]) == (22.0, True)
    assert parse_blob(_patch(LIVE, 24, "AD"))["ac_temp"] == 22.5
    assert parse_blob(LIVE)["ac_temp"] == 41  # C5 live capture: plain, not range-checked
    for raw in ("FF", "80"):  # no reading: never switches the C5 to the half-degree format
        s = parse_blob(_patch(LIVE, 24, raw))
        assert (s["ac_temp"], s["ac_temp_half"]) == (None, False), raw
    assert ac_temp_opcode(24, False) == "741118"  # C5, live-confirmed
    assert ac_temp_opcode(22.0, True) == "7411AC"  # J5/Tiggo app capture
    assert ac_temp_opcode(22.5, True) == "7411AD"


def test_target_soc():
    assert target_soc({"targetSoc": 90}) == 90
    assert target_soc({"targetSoc": 85}) is None
    assert target_soc({"targetSoc": None}) is None
    assert target_soc(None) is None
    assert target_soc({"targetSoc": "90"}) is None


def test_caps_soc_limit():
    assert caps({"vehicleControlConfig": C5_CONFIG})["soc_limit"] is False
    assert caps({"vehicleControlConfig": json.dumps({"socUpperLimit": True})})["soc_limit"] is True


NOTICE_START = "รถของคุณ OMODA C5 EV XXX เริ่มชาร์จแล้ว ระดับแบตเตอรี่: 45.0%"
NOTICE_DONE = "รถของคุณ OMODA C5 EV XXX ชาร์จเสร็จแล้ว ระดับแบตเตอรี่: 100.0%"


def _n(ts, text):
    return {"createdTime": ts, "title": text, "contents": None}


def test_charge_notice():
    assert charge_notice(NOTICE_START) == ("start", 45.0)
    assert charge_notice(NOTICE_DONE) == ("complete", 100.0)
    assert charge_notice("XXX ประตูปลดล็อกอยู่") is None
    assert charge_notice(None) is None


def test_notice_time():
    assert notice_time("2026-11-22 01:32:00") == datetime(2026, 11, 22, 1, 32, tzinfo=UTC)
    assert notice_time("bad") is None


def test_last_charge():
    got = last_charge([
        _n("2026-11-15 14:48:00", NOTICE_DONE),
        _n("2026-11-15 09:13:00", NOTICE_START.replace("45.0", "55.6")),
        _n("2026-11-15 05:06:00", NOTICE_DONE),
    ])
    assert got == {
        "end_soc": 100.0,
        "ended_at": "2026-11-15T14:48:00+00:00",
        "start_soc": 55.6,
        "started_at": "2026-11-15T09:13:00+00:00",
    }
    now = last_charge([_n("2026-11-22 01:32:00", NOTICE_START)])
    assert now["end_soc"] is None and now["start_soc"] == 45.0
    assert last_charge([]) is None


def test_parse_blob_consumption_12bit_and_regen():
    assert parse_blob(LIVE)["consumption"] == 13.6  # b54-55 = 00 88, unchanged
    assert parse_blob(_patch(LIVE, 54, "0FFF"))["consumption"] == 409.5  # 12-bit, not u8(55)
    assert parse_blob(_patch(LIVE, 54, "1388"))["consumption"] == -9.6  # nibble 1: regen, minus 100
    assert parse_blob(_patch(LIVE, 54, "2088"))["consumption"] == 13.6  # other nibbles: no sign
    assert parse_blob(LIVE[:110])["consumption"] is None  # 55 bytes: b55 missing
    assert parse_blob("7700")["consumption"] is None


def test_locate_asks_for_the_address():
    class _Api(CarlinkoApi):
        async def _request(self, method, path, *, body=None, **kw):
            self.body = dict(body)
            return {"lat": 13.7, "lng": 100.5, "address": "Bangkok"}

    api = _Api(None, "a", "p")
    assert asyncio.run(api.locate("SN"))["address"] == "Bangkok"
    assert api.body["showAddress"] == 0  # inverted flag: 0 returns the address


def test_fix_location_repairs_or_drops_shifted_coordinates():
    kl = {"lat": 3.14, "lng": 101.69, "address": "KL"}
    q = lambda lat, lng: {"lat": lat, "lng": lng, "address": "x"}  # noqa: E731
    assert fix_location(None, q(3.14, 10.169), 900) == q(3.14, 10.169)            # first fix: as-is
    assert fix_location(kl, q(3.14, 10.169), 900) == {"lat": 3.14, "lng": 101.69, "address": None}  # lng/10
    assert fix_location(kl, q(3.14, 1.0169), 900)["lng"] == 101.69                 # lng/100
    south = {"lat": 6.12, "lng": 100.3, "address": "s"}
    assert fix_location(south, q(0.612, 100.3), 900)["lat"] == 6.12                # lat/10
    assert fix_location({"lat": 7.0, "lng": 100.47}, q(7.01, 100.47), 900) == q(7.01, 100.47)  # real low-lat fix kept
    assert fix_location(kl, q(0.5, 5.0), 900) is None                              # in band, no fit: drop
    assert fix_location(kl, q(0.314, 101.69), 900) is None                         # lat/10 under 500 km: drop, not kept
    assert fix_location(kl, {"lat": "3.14", "lng": "10.169"}, 900)["lng"] == 101.69  # string coords from the cloud
    assert fix_location(kl, q("x", 1), 900) == q("x", 1)                           # unparseable: untouched
    bkk = {"lat": 13.75, "lng": 100.5}
    assert fix_location(bkk, q(1.35, 103.82), 900) is None                         # real 1380 km move, 15 min: drop...
    assert fix_location(bkk, q(1.35, 103.82), 8 * 3600) == q(1.35, 103.82)         # ...accepted once time allows it
    assert fix_location(kl, q(None, None), 900) == q(None, None)
    bad = {"lat": 3.14, "lng": 10.169}                                             # shifted first fix after restart
    assert fix_location(bad, q(3.14, 101.69), 900) == q(3.14, 101.69)              # heals on the next real fix
    assert fix_location({"lat": 0.612, "lng": 100.3}, q(6.12, 100.3), 900) == q(6.12, 100.3)  # lat case


def test_login_cap_counts_automatic_attempts_only():
    now = __import__("time").monotonic()
    api = _FakeApi(["SN__74010044"])
    api._logins_at = [now] * 6                        # cap spent: 0x44 on an old token does not log in
    with pytest.raises(CarlinkoPermissionError, match="not authorised.*login limit") as exc:
        asyncio.run(api.remote_control("1", "SN", "740100"))
    assert exc.value.outcome == "login_limited"
    assert api.logins == 0

    api = _FakeApi(["SN__74010044", "SN__74010000"])
    api._logins_at = [now - 3601] * 6                 # older than the window: dropped
    asyncio.run(api.remote_control("1", "SN", "740100"))
    assert api.logins == 1 and len(api._logins_at) == 1

    api = _FakeApi([])
    asyncio.run(api.login())                          # config-flow path: not counted
    assert api._logins_at == []


class _Resp:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    status = 200

    async def json(self, content_type=None):
        return {"code": "9997", "msg": "token expired"}


class _StaleSession:
    def request(self, *a, **kw):
        return _Resp()


def test_request_stale_token_relogin_is_capped():
    api = _FakeApi([])
    api._session, api._synced = _StaleSession(), True
    with pytest.raises(CarlinkoError) as e:           # under the cap: one login, retry still stale
        asyncio.run(api.get_vehicles())
    assert api.logins == 1 and e.value.code == "9997"

    api._logins_at = [__import__("time").monotonic()] * 6
    with pytest.raises(CarlinkoError) as e:
        asyncio.run(api.get_vehicles())
    assert api.logins == 1                            # no new login past the cap
    assert type(e.value) is CarlinkoError and e.value.code == "9997"   # original error, not CarlinkoAuthError


def test_frame_ok_rejects_wake_up_frames():
    prev = {"battery_pct": 80, "range_km": 300, "wltc_range": 400, "odometer": 12000}
    assert frame_ok(None, {**prev, "battery_pct": 0}, 60, 0)                 # first frame ever: taken
    assert frame_ok(prev, {**prev, "odometer": 12001}, 60, 0)
    for k in ("battery_pct", "range_km", "wltc_range"):
        assert not frame_ok(prev, {**prev, k: 0}, 60, 0)                     # drop to 0
    assert frame_ok({**prev, "wltc_range": 0}, {**prev, "wltc_range": 0}, 60, 0)   # always-0 field: not frozen
    assert frame_ok(prev, {**prev, "range_km": None}, 60, 0)                 # short blob: not judged
    assert not frame_ok(prev, {**prev, "odometer": 0}, 60, 0)                # odometer 0 / going down
    assert frame_ok({**prev, "odometer": 0}, prev, 60, 0)                    # 0 baseline (wake-up) never judges
    assert not frame_ok(prev, {**prev, "odometer": 11999}, 60, 0)
    assert frame_ok(prev, {**prev, "odometer": 12054}, 60, 0)                # 250 km/h * 60 s + 50 = 54.2 km
    assert not frame_ok(prev, {**prev, "odometer": 12055}, 60, 0)
    assert frame_ok(prev, {**prev, "battery_pct": 0}, 60, 3)                 # 3 rejects in a row: accept


def test_parse_blob_comfort_and_status_bytes():
    s = parse_blob(_patch(_patch(LIVE, 16, "0BB8"), 26, "01"))
    assert s["engine_rpm"] == 3000 and s["ac_compressor"] is True
    assert parse_blob(LIVE)["defrost_front"] is False                       # b42 = 00
    assert parse_blob(_patch(LIVE, 42, "01"))["defrost_front"] is True
    assert parse_blob(_patch(LIVE, 66, "01"))["air_purifier"] is True
    on = _patch(LIVE, 23, "01")
    assert parse_blob(_patch(on, 67, "02"))["ac_level"] == "high"
    assert parse_blob(_patch(on, 67, "00"))["ac_level"] == "low"
    assert parse_blob(_patch(_patch(LIVE, 23, "00"), 67, "02"))["ac_level"] is None  # A/C off
    long = LIVE + "01" + "01" + "00040102"                                   # b73..b78
    s = parse_blob(long)
    assert s["sunshade"] is True and s["rear_defog"] is True
    assert [s[f"tyre_{p}_state"] for p in ("fl", "fr", "rl", "rr")] == [
        "normal", "under_inflated", "insufficient", "incompatible"]
    short = parse_blob(SAMPLE)                                               # 73 bytes: b73+ missing
    assert short["sunshade"] is None and short["rear_defog"] is None and short["tyre_fl_state"] is None
    assert len(s) == len(short) == 52


def test_caps_new_flags_and_c5_gating():
    c = caps({"vehicleControlConfig": C5_CONFIG})
    for k in ("engine", "sunshade", "rear_defog", "ac_level", "tpms_indirect", "purify",
              "windshield_heat", "steer_heat"):
        assert c[k] is False, k
    assert c["quick_heat"] is True
    assert all(c[f"seat_heat_{p}"] == 0 for p in ("l", "r", "lr", "rr"))
    full = caps({"vehicleControlConfig": json.dumps({
        "Engine": True, "sunroofSunshade": True, "tirePressureType": 2,
        "A/C": {"rearWindowDefog": True, "HighLowGear": True}})})
    assert all(full[k] for k in ("engine", "sunshade", "rear_defog", "ac_level", "tpms_indirect"))
    assert caps({"vehicleControlConfig": json.dumps({"tirePressureType": "x"})})["tpms_indirect"] is False


def test_v0031_opcodes_match_spec():
    from carlinko import const as c
    assert c.OP_SEAT["seat_heat_l"] == "7415" and c.OP_SEAT["seat_heat_rr"] == "7419"
    assert c.OP_SEAT["seat_vent_l"] == "741A"                     # vents unchanged
    assert c.OP_QUICK_HEAT == "741F01"
    assert (c.OP_WINDSHIELD_HEAT_ON, c.OP_STEER_HEAT_ON, c.OP_PURIFIER_ON) == ("742301", "742401", "742501")
    assert (c.OP_SUNSHADE_OPEN, c.OP_REAR_DEFOG_ON, c.OP_ENGINE_ON, c.OP_ENGINE_OFF) == (
        "742801", "742901", "740700", "740800")
    assert c.OP_AC_LEVEL == {"low": "742600", "high": "742602"}
    assert not hasattr(c, "OP_SEAT_HEAT_UNUSED")


def test_concurrent_relogins_share_one_login():
    class _Slow(_FakeApi):
        async def login(self):
            await asyncio.sleep(0)  # let the second caller reach _relogin while this one logs in
            return await super().login()
    api = _Slow([])

    async def both():
        await asyncio.gather(api._relogin(CarlinkoError("stale", "9997")),
                             api._relogin(CarlinkoError("stale", "9997")))
    asyncio.run(both())
    assert api.logins == 1 and len(api._logins_at) == 1


def test_failed_automatic_login_still_counts():
    class _Fails(_FakeApi):
        async def login(self):
            raise CarlinkoError("login refused")
    api = _Fails([])
    with pytest.raises(CarlinkoError, match="login refused"):
        asyncio.run(api._relogin(CarlinkoError("stale", "9997")))
    assert len(api._logins_at) == 1


def test_push_blob_only_unprompted():
    push = json.dumps({"action": 6, "msg": "来新消息了", "data": LIVE})
    assert push_blob(push) == LIVE
    assert push_blob(json.dumps({"action": 6, "msg": "成功", "data": LIVE})) is None  # cached reply
    assert push_blob(json.dumps({"action": 0, "msg": "来新消息了", "data": LIVE})) is None
    assert push_blob(json.dumps({"action": 6, "msg": "来新消息了", "data": 5})) is None
    assert push_blob("not json") is None and push_blob("[1]") is None
    for short in ("", LIVE[:20]):  # too short to carry the fields frame_ok judges
        assert push_blob(json.dumps({"action": 6, "msg": "来新消息了", "data": short})) is None


def test_merge_push_keeps_poll_only_fields():
    prev = {"online": True, "target_soc": 90, "last_charge": {"end_soc": 80}, "last_push": "t", "battery_pct": 1}
    s = merge_push(prev, LIVE, 1.375)
    assert s["raw"] == LIVE and s["tyre_fl_pressure"] == 273.6
    assert (s["online"], s["target_soc"], s["last_charge"], s["last_push"]) == (True, 90, {"end_soc": 80}, "t")
    assert s["battery_pct"] == parse_blob(LIVE)["battery_pct"]          # blob fields come from the push
    assert merge_push(None, LIVE, 1.375)["online"] is None
    with pytest.raises(CarlinkoError):
        merge_push(prev, "zz", 1.375)


def test_ws_url_never_logs_in():
    class _Disc(_FakeApi):
        def __init__(self, reply):
            super().__init__([])
            self.reply, self.kw = reply, None
        async def _request(self, method, path, **kw):
            self.kw = (path, kw)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
    api = _Disc("ws://10.0.0.1:4002/")
    assert asyncio.run(api.ws_url("SN1")) == "ws://10.0.0.1:4002/"
    assert api.kw[0] == "/netty/getConnect/2/SN1" and api.kw[1]["retry"] is False
    assert asyncio.run(_Disc("https://h:4002/").ws_url("SN1")) == "wss://h:4002/"
    fb = "ws://wss-cqr-sea.hzhjcl.com:4002/"
    assert asyncio.run(_Disc(None).ws_url("SN1")) == fb
    assert asyncio.run(_Disc("ftp://x").ws_url("SN1")) == fb
    api = _Disc(CarlinkoError("stale", "9997"))
    assert asyncio.run(api.ws_url("SN1")) == fb and api.logins == 0


def test_ws_url_logs_endpoint_without_path(caplog):
    class _Disc(_FakeApi):
        async def _request(self, method, path, **kw):
            return "https://h.example:4002/x?token=SECRET"
    with caplog.at_level(logging.DEBUG, logger="carlinko.api"):
        assert asyncio.run(_Disc([]).ws_url("SN1")) == "wss://h.example:4002/x?token=SECRET"
    assert "push endpoint wss://h.example:4002 (fallback=False)" in caplog.text
    assert "SECRET" not in caplog.text


@pytest.mark.parametrize("path", [
    "/user/vehicle/state/987654", "/user/vehicle/isOnline/987654", "/netty/getConnect/2/SN987654",
    "/user/device/manage/terminalNoticeConfig/987654",
])
def test_request_logs_and_errors_carry_no_ids(path, caplog):
    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            return {"code": "0000", "data": None}

    class _Session:
        fail = False

        def request(self, method, url, **kw):
            if self.fail:
                raise TimeoutError(f"Connection timeout to host {url}?vehicleId=987654")
            return _Resp()

    api = CarlinkoApi(_Session(), "a", "p")
    api._synced = True
    with caplog.at_level(logging.DEBUG, logger="carlinko"):
        asyncio.run(api._request("GET", path, sign_params={}))
    assert path.rsplit("/", 1)[0] in caplog.text and "987654" not in caplog.text
    api._session.fail = True
    with pytest.raises(CarlinkoError, match="timeout to host https://") as err:
        asyncio.run(api._request("GET", path, sign_params={}))
    assert "987654" not in str(err.value)


def _frame(raw, kw=6.0, state=1):
    return {"raw": raw, "charge_power_kw": kw, "charge_state": state}


def test_charge_meter_adds_up_a_session():
    m = ChargeMeter()
    for minute in range(61):  # 6 kW for one hour
        m.update(_frame(minute), minute * 60)
    assert m.kwh == pytest.approx(6.0)
    m.update(_frame("done", 0.0, 2), 61 * 60)
    m.update(_frame("driving", 30.0, 2), 62 * 60)  # regen bytes after "complete"
    m.update(_frame("driving2", 30.0, 0), 63 * 60)
    assert m.kwh == pytest.approx(6.05)  # half of the last minute, nothing after it


def test_charge_meter_ignores_a_repeated_frame():
    """The car went offline mid-charge: hours of the same frame add nothing."""
    m = ChargeMeter()
    m.update(_frame("a"), 0)
    for t in range(60, 4 * 3600, 60):
        m.update(_frame("a"), t)
    assert m.kwh == 0
    m.update(_frame("b"), 4 * 3600)  # back online, still a 4 h hole
    assert m.kwh == 0
    m.update(_frame("c"), 4 * 3600 + 60)
    assert m.kwh == pytest.approx(0.1)


def test_charge_meter_counts_steady_power_behind_a_short_repeat():
    m = ChargeMeter()
    m.update(_frame("a"), 0)
    m.update(_frame("a"), 60)
    m.update(_frame("b"), 120)
    assert m.kwh == pytest.approx(0.2)


def test_charge_meter_without_a_power_reading():
    m = ChargeMeter()
    m.update(_frame("a", None), 0)
    m.update(_frame("b", None, None), 60)
    assert m.kwh == 0
