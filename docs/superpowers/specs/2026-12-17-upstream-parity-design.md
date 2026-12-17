# Upstream parity: decode fixes, more controls, realtime push

Date: 2026-12-17 · Status: approved by the owner 2026-12-17

## Intent

Two other open-source CarLinko projects have moved ahead of us:
[jebentancour/ha-carlinko](https://github.com/jebentancour/ha-carlinko) (HA integration, 10★)
and [GodrezJr2/openlinko](https://github.com/GodrezJr2/openlinko) (self-hosted dashboard, 38★).
They decode some bytes more correctly, know more refusal codes and controls, and push state
in realtime. The owner wants everything recommended from that comparison brought into
thititongumpun/ha-carlinko, so it is correct for the Omoda C5 EV (Thailand) and useful to
owners of other Chery Group cars in other climates.

## Goals

Three releases, in order. Each ships on its own.

### v0.0.30: fix what we report wrongly, harden the client

1. **Consumption (b54-55).** Today `u8(55) * 0.1` (`api.py`, `parse_blob`). Correct decode
   (jebentancour `blob.py`): 12-bit `((b54 & 0x0F) << 8 | b55) * 0.1`, minus 100 when
   `b54 >> 4 == 1` (regen, negative). Same value as today while b54 is 0 (C5 sample: 13.6).
2. **Shifted coordinates.** The cloud sometimes returns lat/lng with the decimal point
   moved by 10 or 100 (code `0000`, Tiggo 7, Malaysia; openlinko `docs/LOCATION.md`).
   Repair or drop in `api.locate()`: a longitude in ±18 or latitude in ±9 that becomes
   plausible near the previous fix ×10/×100 gets repaired; otherwise drop the fix and keep
   the previous location. Builder settles the exact rule from openlinko's code.
3. **`showAddress`.** It is inverted: `1` returns `address: null`, `0` returns the address
   (openlinko `docs/api-map.md`). Send `0`; the Nominatim fallback in the coordinator stays
   for regions where the cloud has no address.
4. **Wake-up frames.** The first frame after the car wakes often has odometer 0, both ranges
   0, battery 0 % or setpoint 32 (jebentancour #12, `blob.py:53-107`). Reject the whole
   frame and keep the previous good state (only when a previous state exists; the first
   ever frame is taken as-is). Rules: battery, range or WLTC range dropping from non-zero to 0 →
   reject (a field that is 0 in the previous good state too is accepted, so a PHEV on an
   empty pack or a model that always reports 0 is not frozen); odometer going down, or up
   by more than `250 km/h × elapsed + 50 km` (jebentancour's bound) → reject. After 3
   rejections in a row the next frame is accepted anyway, so a bad baseline cannot freeze
   the car. Rejection is logged at debug.
5. **Re-login cap.** One account was disabled by CarLinko in Nov 2026 (openlinko README).
   Cap automatic logins (stale-token retry in `_request` and the 0x44 retry in
   `remote_control`) at 6 per rolling hour; past the cap, raise the original error instead
   of logging in. Config-flow logins (setup, reauth, reconfigure) are not counted. The counter lives on
   the `CarlinkoApi` object (api.py stays HA-free), so it resets on reload/restart; HA's own
   setup-retry backoff bounds that path.
6. **Refusal codes.** Replace the A/C-only `_AC_REFUSALS` table with jebentancour's ~40-code
   table (`custom_components/carlinko/const.py:132-178` in their repo), applied to every
   74xx command in `control_verdict`. Keep our specific A/C wording where it differs.

### v0.0.31: more readings and controls, hidden where the car lacks them

Every new entity is gated by `caps()` from the car's own `vehicleControlConfig`, the way
seat vents are today. On the owner's C5 the config says no seat heat, steering heat,
windshield heat, air purifier, engine or gear, so none of those appear in the owner's Home
Assistant. This reverses the Sep 2026 "no heating entities" decision (`const.py`
`OP_SEAT_HEAT_UNUSED` comment): heating is now supported for other owners.

Readings (binary_sensor/sensor):
- A/C compressor b26, engine RPM b16-17 (PHEV only), ignition b5 (if distinct from our
  `hv_state`), front defrost state b42 (also gives the existing defog switch a real state),
  air purifier b66, A/C level b67 (0 low, 2 high), rear defog b74, sunshade b73.
- Indirect-TPMS status per wheel b75-78 (0/3/5/6/7 normal, 1 insufficient, 2 incompatible,
  4 under-inflated), only on cars whose config says indirect TPMS
  (`tirePressureType == 2`) and only when the frame is long enough.

Controls (switch/select/button, encrypted like every 74xx command):
- Seat heat, 4 seats: selects with levels, opcodes `7415/7416/7417/7419` + `00-03`
  (already in `OP_SEAT_HEAT_UNUSED`; state from b32-41 like the vents).
- Windshield heat `7423 01/00`, steering-wheel heat `7424 01/00`, air purifier
  `7425 01/00`, rear defog `7429xx`, sunshade `7428xx`: switches (sunshade may be a cover).
- Quick heat `741F01`: button. Shown only where `RapidHeat` is true, which includes the
  C5 (owner's decision: no per-model exception; the owner can disable the entity in HA).
- PHEV engine on/off `740700`/`740800` and A/C level low/high `742600`/`742602`.
None of these opcodes is runtime-confirmed on any car (both upstreams say static decode
only). The README marks them "untested; report if it works".

### v0.0.32: realtime push over WebSocket (opt-in)

Protocol (openlinko `docs/api-map.md`, `tools/logger.py`; jebentancour `ws_monitor.py`):
- URL from `GET /netty/getConnect/2/{deviceSn}` (signed REST), fallback
  `ws://wss-cqr-{region}.hzhjcl.com:4002/`. Plain `ws`: the token travels unencrypted.
- Send `{"action":1,"data":{"token":…,"vehicleId":…}}`, expect `{"action":1,"code":"0000"}`.
  Non-`0000` → the socket never logs in by itself: it closes and waits for the next
  reconnect, by which time polling (which already re-logs in on stale-token codes) has
  refreshed `api.token`. So a socket fault cannot spend the login budget.
- Heartbeat `{"action":0,"data":{"sn":deviceSn}}` every 5 s. The cloud pushes `action:6`
  frames on any change, marked `msg == "来新消息了"`. Only those pushes update state: a
  reply to our own `{"action":6}` request is the cloud's cached blob and could overwrite
  fresher polled state (jebentancour `ws_monitor.py:209-215`). We do not send periodic
  `action:6` requests. The `data` is the
  same hex blob as `/user/vehicle/state`, parsed by the existing `parse_blob`.
- Reconnect with backoff 3 s doubling to 120 s; a session over 120 s resets it.
- Silence watchdog: no push for 60 min (a parked car may legitimately be quiet; seen silent
  for 12 h while heartbeats succeed, jebentancour #12) → close and reconnect. A reconnect
  costs no login, and polling covers the gap either way.
- Force IPv4 (openlinko saw the handshake hang on IPv6).

Integration: **alongside polling** (owner's choice). Polling stays at 60 s, unchanged. A
pushed frame goes through the same wake-up-frame rejection, then updates that vehicle's
`state` in `self.data` and calls `async_update_listeners()` (not `async_set_updated_data`,
which would reset the 60 s poll timer and starve location/notices); fields the poll adds (online, location,
notices, target_soc) are carried over from the current data. One socket per vehicle,
started on setup, stopped on unload. Off by default, enabled in a new Options flow
("Realtime updates (unencrypted connection)").

Status after v0.0.32: implemented and shipped (README, site EN/TH, 48 tests).

## Non-goals

- Bluetooth (jebentancour's BLE mode).
- Trip, charge-session, battery-health or cost history (openlinko's SQLite features); HA's
  recorder and statistics already cover the owner's needs.
- Changing the tyre temperature formula (`*0.5-25` vs vendor `*0.65-40`); needs a hot-tyre
  reading first.
- Changing the poll interval or making it configurable.
- Lovelace card changes.

## Anti-goals

- Buttons or switches on the C5 that do nothing. Anything the C5 config says it lacks must
  not be created.
- Getting the account disabled: no unbounded login loops, from polling, control or WebSocket.
- A WebSocket fault breaking polling: push is a bonus, polling remains the source of truth.

## Constraints

- `api.py` and `const.py` stay HA-free (tests and `tools/cli.py` import them).
- Ponytail: smallest complete change, reuse existing patterns (`caps()` flags, `OP_SEAT`
  selects, `CarlinkoEntity`), no new dependencies (aiohttp has WebSocket support).
- Every behaviour change gets a failing test first in `tests/test_api.py` (HA-free).
  The WebSocket session logic is tested against a fake socket, not the network.
- Translations for every new entity in `strings.json`, `translations/en.json`, `th.json`.
- README and the bilingual site updated per release; version bumped in the 5 usual files.

## Approaches considered (WebSocket)

1. **Alongside polling (chosen).** Keep the 60 s poll; pushed frames update state early.
   Robust: if the socket goes silent, data still flows. Cost: no reduction in requests.
2. **Replace polling.** Poll every 15 min as a fallback, rely on push. Fewer requests, but
   needs silence detection that switches polling back to fast; more code and more ways to
   show stale data. Rejected by the owner.

## Calls made by the author (check these)

- Wake-up frames are rejected whole, not field-by-field.
- Shifted coordinates are repaired when unambiguous, otherwise the previous fix is kept.
- Login cap is 6/hour, shared by the automatic REST paths; the WebSocket never logs in.
- Wake-up rejection only on drops to 0 and odometer jumps, with accept-after-3.
- Only unprompted pushes update state; watchdog 60 min.
- WebSocket is per vehicle, opt-in via a new Options flow.
- Releases are split three ways so the risky part (WebSocket) ships last.

## Config keys (found by the builder check, jebentancour `capabilities.py`)

`Engine`, `A/C.HighLowGear`, `A/C.rearWindowDefog`, `sunroofSunshade`, `tirePressureType`.
Sunshade `742800/742801`, rear defog `742900/742901`.

## Left to the builder

- Exact capability-config key names for engine, gear, rear defog, sunshade and indirect
  TPMS (read jebentancour `const.py`/`blob.py`); if a key is unknown, gate on the byte being
  present in the frame instead.
- Entity types (switch vs select vs cover) where the levels are unclear.
- The precise coordinate-repair rule and watchdog timeout.

## Deferred from the v0.0.30 build reviews (pick up in v0.0.31+)

Status after v0.0.31: all done except the coordinator wiring tests, which stay deferred because the
suite is HA-free, and the `_fix_at` half of the timer item: the Fable review showed that holding that
clock while parked lets a shifted fix pass after about 2 h (KL, Singapore), so it restarts on every
accepted fix again. `_state_at` still advances only on a changed frame.

- Card: `src/carlinko-card.ts` "used today" = driven × consumption, so it goes negative now that consumption is negative while regenerating.
- `_fix_at` / `_state_at` advance on a repeated stale cloud value; after a coverage gap a real move is dropped (in the bands) or 3 frames rejected. Advance only when the value changed.
- Concurrent poll + command on a stale token each log in (bounded by the cap); an `asyncio.Lock` around `_relogin` is the next hardening.
- Tests: a failed automatic login still counts; `_LoginFails` should assert "login limit" is absent; coordinator wiring of `fix_location`/`frame_ok` is untested (HA-free suite).
- A repaired fix returns floats while an untouched one keeps the cloud's strings → one extra Nominatim call.
- README/en.ts troubleshooting sentence reads awkwardly after the inserted refusal-code clause.
