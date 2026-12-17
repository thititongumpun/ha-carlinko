"""Constants for the CarLinko integration.

HA-free on purpose: imported by ``api.py``, the tests and ``tools/cli.py``.
``PLATFORMS`` lives in ``__init__.py`` because it needs ``homeassistant.const``.
"""

from __future__ import annotations

DOMAIN = "carlinko"

SIGN_KEY = b"mYj3fzMpn77bir66"  # app-global key from the CarLinko APK, not a user secret (see README credits)
API_HOST = "https://cqr-api-{region}.hzhjcl.com"
REGIONS = ["sea", "ap", "emea", "me", "naf", "saf", "sam", "uzb", "vn"]
DEFAULT_REGION = "sea"
API_VERSION = "1.12.0"
USER_AGENT = "Dart/3.10 (dart:io)"

STALE_TOKEN_CODES = {"9997", "40001", "40003", "401", "1001", "1002"}
CODE_OK = "0000"

SCAN_INTERVAL = 60  # seconds
LOCATE_EVERY = 15  # every Nth refresh

OP_LOCK = "740100"
OP_UNLOCK = "740200"
OP_AC_ON = "741001"
OP_AC_OFF = "741000"
# + one byte. The C5 takes plain °C (741118 = 24 °C, 2026-11-18); a J5/Tiggo uses 0x80 + 2 x °C.
OP_AC_TEMP = "7411"
OP_STOP_CHARGING = "742701"
OP_WINDOWS_CLOSE = "740500"
OP_WINDOWS_OPEN = "740600"
OP_WINDOWS_VENT = "740E00"
OP_FIND_CAR = "740400"
OP_TRUNK_OPEN = "740300"
OP_TRUNK_CLOSE = "740A00"
OP_SUNROOF_CLOSE = "740F00"
OP_SUNROOF_OPEN = "740F01"
OP_SUNROOF_TILT = "740F02"
OP_DEFOG_ON = "741201"
OP_DEFOG_OFF = "741200"
OP_QUICK_COOL = "742001"
# Seat comfort: opcode prefix + level 00-03. Each select is gated on caps(),
# so a car without seat heating (the Thai C5) never shows those.
OP_SEAT = {
    "seat_heat_l": "7415",  # ponytail: static decode (jebentancour), unconfirmed
    "seat_heat_r": "7416",
    "seat_heat_lr": "7417",
    "seat_heat_rr": "7419",
    "seat_vent_l": "741A",
    "seat_vent_r": "741B",
    "seat_vent_lr": "741C",
    "seat_vent_rr": "741E",
}
# ponytail: static decode (jebentancour), unconfirmed on any car
OP_QUICK_HEAT = "741F01"
OP_WINDSHIELD_HEAT_ON = "742301"
OP_WINDSHIELD_HEAT_OFF = "742300"
OP_STEER_HEAT_ON = "742401"
OP_STEER_HEAT_OFF = "742400"
OP_PURIFIER_ON = "742501"
OP_PURIFIER_OFF = "742500"
OP_SUNSHADE_OPEN = "742801"
OP_SUNSHADE_CLOSE = "742800"
OP_REAR_DEFOG_ON = "742901"
OP_REAR_DEFOG_OFF = "742900"
OP_ENGINE_ON = "740700"
OP_ENGINE_OFF = "740800"
OP_AC_LEVEL = {"low": "742600", "high": "742602"}

OP_INIT = "77"

CONF_ACCOUNT = "account"
CONF_TOKEN = "token"
CONF_REALTIME = "realtime"

WS_FALLBACK = "ws://wss-cqr-{region}.hzhjcl.com:4002/"
WS_PUSH_MSG = "来新消息了"  # msg of an unprompted push; replies to our own frames say "成功"
WS_HEARTBEAT_S = 5
WS_REPLY_TIMEOUT_S = 15
WS_LOGIN_TIMEOUT_S = 10
WS_SILENCE_S = 3600
WS_BACKOFF_MIN_S = 3
WS_BACKOFF_MAX_S = 120
WS_STABLE_S = 120
