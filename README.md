# CarLinko for Home Assistant — unofficial integration

[![Version](https://img.shields.io/github/v/release/thititongumpun/ha-carlinko?label=version)](https://github.com/thititongumpun/ha-carlinko/releases)
[![HA Marketplace](https://img.shields.io/badge/HA%20Marketplace-custom%20repository-41BDF5.svg)](https://www.hacs.xyz/docs/marketplace/)
![HA 2025.1+](https://img.shields.io/badge/Home%20Assistant-2025.1%2B-blue)

Bring your **Omoda**, **Jaecoo**, **Lepas** or **Chery** car into Home Assistant — battery, charging, tyres,
door lock, A/C and remote controls — if it is one of the cars managed by the **CarLinko** app.

Sign in with your CarLinko account and the integration polls the same cloud API the phone app uses,
exposing the car as normal Home Assistant entities plus a ready-made Lovelace card.

[FAQ in English](#faq) · [คำถามที่พบบ่อยภาษาไทย](#คำถามที่พบบ่อย)

> **Unofficial and unaffiliated.** This project is not made, endorsed or supported by CarLinko,
> Chery, Omoda, Jaecoo or Lepas. It talks to a reverse-engineered private API; an app update can break it
> at any time. Use at your own risk.

<p align="center">
  <img src="docs/screenshots/card.gif" width="360" alt="carlinko-card loading on an Omoda C5 EV">
  <img src="docs/screenshots/dashboard.png" width="360" alt="Thai dashboard">
  <img src="docs/screenshots/charging.png" width="360" alt="My Car dashboard">
  <img src="docs/screenshots/charging-now.png" width="360" alt="Card while AC charging: 6.2 kW, time left, Stop charging button">
  <img src="docs/screenshots/12vandspeed.png" width="360" alt="12 V battery and speed history">
</p>

## Will it work with my car?

If your car is managed through the **CarLinko** app, it is worth trying. The integration talks to
the app's account API, not to any one model, so the cars it supports are whatever CarLinko supports —
sold as Omoda, Jaecoo, Lepas or Chery across Thailand, Malaysia, Indonesia, Vietnam, UAE, Uzbekistan,
South Africa and elsewhere.

| Car | Status |
|---|---|
| **Omoda C5 EV** (Thailand) | Developed and tested against daily. Everything in this README is confirmed here. |
| **Jaecoo J5** | Lock/unlock, windows, tailgate and stop-charging confirmed by an upstream contributor. |
| **Lepas L6** | Runs on the CarLinko app (owner-confirmed). Integration untested — reports welcome. |
| Chery, Omoda, Jaecoo and Lepas models on CarLinko generally | Expected to work. Untested — reports welcome. |

Only the C5 EV is verified by the author. On another model expect the core telemetry to work and
some decoded fields to be wrong or missing: the 73-byte telemetry blob is reverse-engineered and
roughly a third of it is still unidentified, so model-specific fields (A/C temperature, tyre
pressure on cars with indirect TPMS) may read nonsense or stay unknown.

**If you try it on another car**, please
[open an issue](https://github.com/thititongumpun/ha-carlinko/issues) saying which model and what
did or did not work — including "it just worked". That is the only way this list grows. If something
decodes wrong, [Decoding unknown telemetry bytes](#decoding-unknown-telemetry-bytes) has the capture
tooling to pin it down.

## Features

- **Telemetry** every 60 s: battery %, range, odometer, speed, 12 V battery, consumption, WLTC range
- **Charging**: status, AC/DC mode, power, time remaining, plugged-in and charging flags
- **Tyres**: pressure and temperature for all four corners, decoded from the telemetry blob; a per-wheel status on cars with indirect TPMS
- **Body**: door lock state, doors (all four, individually), tailgate, windows, sunroof, A/C, A/C compressor, high-voltage (car on) state, cloud online; engine RPM on plug-in hybrids
- **Controls**: lock / unlock, A/C on / off, A/C temperature, A/C level, defog, rear defog, quick cool, quick heat, seat ventilation and heating, windshield and steering-wheel heating, air purifier, sunshade, engine on / off (plug-in hybrids), windows open / close / vent, tailgate, sunroof, find car, stop charging
- **Only the entities your car has.** `/user/vehicle` publishes a per-model capability list, and
  every optional entity is gated on it — no sunroof cover on a car without a sunroof, no seat vent
  select on a car without ventilated seats
- **Location**: GPS device tracker every 15 min, with a street address (OpenStreetMap fallback when
  CarLinko has none). Works even if your CarLinko app build has no map screen — the coordinates come
  from the account API, not the app's UI
- **Vehicle image**: the CDN render of your exact car, as an `image` entity
- **Service reminder**: last service odometer / date + intervals on the device page → km and days until service, overdue state
- **Lovelace card** `custom:carlinko-card` (car image, battery ring, range, state, quick actions, driven today / week / month, efficiency, tyre grid), plus a full Thai dashboard example
- **English and Thai** translations for the setup flow, every entity, and enum states
- Token persisted across restarts (CarLinko allows one session per account), automatic re-login (at most 6 an hour, so a fault cannot get the account blocked), re-auth flow
- No extra Python dependencies

## Installation

### Marketplace (Home Assistant 2026.11+, recommended)
Since 2026.11, HACS is built into Home Assistant as the **Marketplace**.

1. **Settings → Marketplace → Add from link**, enter `https://github.com/thititongumpun/ha-carlinko`
   (custom repositories need the one-time GitHub sign-in the Marketplace asks for)
2. Open **CarLinko** and select **Install**. The setup flow opens straight away, no restart needed.
   Updates still ask for a restart.

Already had it through HACS? The Marketplace takes over your HACS repositories on the first start after
updating Home Assistant, so there is nothing to reinstall.

### HACS (Home Assistant before 2026.11)
1. HACS → Integrations → ⋮ → **Custom repositories** → add `https://github.com/thititongumpun/ha-carlinko` as *Integration*
2. Install **CarLinko**, restart Home Assistant

### Manual
Copy `custom_components/carlinko` into `config/custom_components/` and restart.

## Configuration

Settings → Devices & services → **Add integration** → *CarLinko*:

| Field | Value |
|---|---|
| Account | e-mail or phone registered in the CarLinko app |
| Password | your CarLinko password |
| Region | `sea` for Thailand / Malaysia / Indonesia (default); `ap`, `emea`, `me`, `naf`, `saf`, `sam`, `uzb`, `vn` |

Each vehicle on the account becomes a device named after its licence plate.

### Owner account or shared account

Keep the owner account on your phone and share the car with a separate account for Home Assistant.
CarLinko allows **one session per account**. Separate accounts avoid competing logins.
After the November 2026 T-Box update, an older share on an Omoda C5 EV still allowed status
checks, but the car refused commands.

If you see *No operation permission*, [try the phone app test](#faq) first. If the shared account
also fails in the app, check its permissions. If needed, disable the integration again and have
the owner remove and renew the share while the car is awake and online. Accept the invitation
with the shared account, wait a few minutes, then sign out of that account on the phone before
enabling the integration again.
If only the owner account can send commands, you can switch to it, but the phone may be signed out.

To switch an existing setup: **Settings → Devices & services → CarLinko → ⋮ → Reconfigure** (v0.0.18+)
and sign in with the other account. Entities, history and dashboards are kept.

### Realtime updates (optional)

Turn it on in **Settings → Devices & services → CarLinko → Configure** with the **Realtime updates**
toggle. Saving reloads the integration.

- It runs **alongside the 60 s poll**. Polling stays the source of truth.
- **The connection is not encrypted.** CarLinko serves the socket over `ws://`, so your login token
  travels in plain text. That is why it is off by default.
- The socket **never logs in by itself**. It reuses the token that polling keeps fresh. If the token
  is refused, it waits and reconnects later.
- While it is on, a diagnostic sensor **Last realtime update** (`last_push`) shows when the last
  push arrived.
- A parked car may push nothing for hours; that is normal. The socket reconnects after 60 min of
  silence.

## Lovelace card

Add the resource once: Settings → Dashboards → ⋮ → Resources → `/carlinko/carlinko-card.js?v=0.0.36`, type **JavaScript module**. Then:

```yaml
type: custom:carlinko-card
battery_kwh: 61      # usable pack size, for "energy left"
mask_plate: true     # show the plate as B •••• PGB
```

Options, a sections-view example and a full Thai dashboard (Mushroom + ApexCharts) are in
[docs/card.md](docs/card.md) and [docs/dashboard-th.yaml](docs/dashboard-th.yaml).

## Entities

| Platform | Entities |
|---|---|
| Sensor | battery, range, odometer, speed, 12 V battery voltage, energy consumption (negative while regenerating), rated range (WLTC), charging power, charging energy (kWh total), charging time remaining, charging status, charging mode, charge target (estimated), last charge (end %, with start % and times as attributes), A/C target temperature, distance until service, days until service, next service, tyre pressure ×4, tyre temperature ×4, tyre status ×4 (indirect TPMS only); plug-in hybrids also get fuel %, fuel range, total range (EV + fuel), fuel consumption and engine RPM |
| Binary sensor | charging, cable connected, door open (any), driver / passenger / rear-left / rear-right door, tailgate open, windows open, air conditioning, A/C compressor, high-voltage system (car on), online |
| Lock | door lock |
| Switch | air conditioning, defog, rear window defog, windshield heating, steering-wheel heating, air purifier, sunshade (on = open), engine (plug-in hybrids) |
| Number | A/C temperature (15–31 °C, cars that report `SetTemperature`), service settings |
| Select | seat ventilation and seat heating, per seat (off / level 1-3); A/C level (low / high); charge limit (80 / 90 / 100 %), cars whose app has the slider (`socUpperLimit`) |
| Event | vehicle notices (charging started / finished, door open, door unlocked, lights on), fired as they arrive |
| Cover | windows, tailgate, sunroof (open / close / tilt) |
| Button | find car, open windows, close windows, vent windows, quick cool, quick heat, stop charging |
| Device tracker | location (+ `address` attribute) |
| Image | vehicle image |
| Number (config) | last service odometer, service interval km, service interval days, charge estimate calibration |
| Date (config) | last service date |

## Charge target

The car does not report the SoC limit you set on its charging screen, and there is
no command to change it. **Charge target (estimated)** infers it while charging:
the car's own remaining-time estimate already accounts for the limit, so the
target is the current charge plus the energy still to be delivered.

**Charge estimate calibration** is a fitted constant in kWh, *not* your pack's
rated capacity — adjust it until the estimate matches a target you know you set.
It reads low because it absorbs charging losses and the top-end taper: an Omoda
C5 EV with a 61 kWh LFP pack fits at ~55 kWh (the default), and entering 61
makes a true 100 % read 98. LFP packs need a lower value than their rating
because the flat voltage curve gives them a long balancing phase at the top.
The reading is
deliberately not clamped to 100 %: a target that settles above or below your real
limit is the signal to adjust the capacity. Above roughly 90 % the car tapers and
pads its estimate, so a true 100 % shows as 95-105 %. The sensor is unavailable
whenever the car is not charging.

## Charging energy

**Charging energy** adds up the charging power the car reports, at home and at public chargers, and keeps
its total across restarts. To see charging per day, month or year, add it under **Settings → Dashboards →
Energy → Individual devices**.

It is an estimate, not a meter reading:

- It counts what the car reports, sampled about once a minute. Your wall meter or charger bill can differ.
- It only counts while Home Assistant is running and the car is online. A gap longer than 10 minutes is
  left out, so the total can read low but never invents energy.

### Monthly cost of the car

[docs/ev-ledger.yaml](docs/ev-ledger.yaml) is a ready-made package that turns this into a monthly ledger: charging cost
with separate home and public prices, tolls from [Thailand Easy Pass](https://github.com/thititongumpun/ha-easypass-th),
distance, THB per km, and a summary on the last evening of the month. Setup steps are at the top of the file.

## Service reminder

Dealers rarely log visits into CarLinko, so the integration tracks them itself. On the car's device page
set **Last service odometer** and **Last service date** after each visit. Intervals default to
20,000 km / 365 days and are editable per car. The sensors update immediately, no reload.

Example automation, a month ahead and again when overdue (replace `CAR` with your entity prefix):

```yaml
alias: Car service reminder
triggers:
  - trigger: numeric_state
    entity_id: sensor.CAR_distance_until_service
    below: 1000
  - trigger: numeric_state
    entity_id: sensor.CAR_days_until_service
    below: 30
  - trigger: state
    entity_id: sensor.CAR_next_service
    to: overdue
actions:
  - action: notify.mobile_app_YOUR_PHONE
    data:
      title: Car service due
      message: "{{ states('sensor.CAR_distance_until_service') }} km / {{ states('sensor.CAR_days_until_service') }} days left"
```

## Tyres

Pressure and temperature for all four corners come out of the same telemetry blob as everything
else — no extra request. Both scalings were confirmed against the CarLinko app on an Omoda C5 EV:

| Field | Bytes | Scaling |
|---|---|---|
| Pressure | 44–47 | `kPa = raw × scale`, scale from the model's `appKpaFormula` (C5 1.373; 1.375 if absent). Tiggo 7/8 PHEV / CSH always use 1.779, matched by model name |
| Temperature | 48–51 | `°C = raw × 0.5 − 25` |

Order is front-left, front-right, rear-left, rear-right. `0x00` and `0xFF` mean "no reading" and
surface as unknown rather than a bogus zero.

Pressure is stored in kPa. To read it in psi, set the unit per entity in Settings → Devices &
services → Entities → ⚙. The card and the dashboard example both follow whatever unit you pick —
they rate each tyre against the average of the corners that are reporting (amber below 95%, red
below 90%) rather than against a fixed target, so there is nothing to configure per car.

Resolution is one raw count, i.e. about 0.2 psi on the C5 and 0.26 psi on the Tiggo.

## Caveats

- **One session per account.** Logging in from Home Assistant can sign the phone app out and vice versa. The token is stored, so restarts don't re-login. A [shared account](#owner-account-or-shared-account) avoids this.
- **Charge limit select** (80 / 90 / 100 %) comes from the fork-documented `targetSoc` REST call. The C5 EV does not support it (set in the car); expected on cars like the Lepas L6, not yet confirmed.
- **Vehicle notices** are polled every 15 min, so an event can arrive up to 15 min late, and the text follows the account's app language (Thai on a Thai account; English wording is a guess).
- **Static-decode commands.** A/C on/off, defog, quick cool, seat vent, find car and sunroof opcodes come from the app's decompiled code and are not yet confirmed on every car. Lock/unlock, windows open/close/vent, tailgate and stop-charging are runtime-confirmed (Omoda C5 EV, Jaecoo J5).
- **A/C temperature** sends `7411` + the plain °C value (`741118` = 24 °C), runtime-confirmed on the Omoda C5 EV, where the target-temperature sensor reads the same plain °C. Cars that report `0x80 + 2 × °C` in that byte (Jaecoo J5, Tiggo 7) get a half-degree slider, and the integration sends the same format back (`7411AC` = 22.0 °C). That format comes from app captures and has not been tested on a real J5 or Tiggo yet; please open an issue if the slider is refused.
- **Tyre pressure** depends on the car having direct TPMS. Confirmed working on the C5 EV; cars with indirect TPMS report no data and the entities stay unknown.
- **Seat ventilation and quick cool** are gated on the car's own capability list but the blob byte
  offsets behind the seat levels come from another project's capture and are not yet confirmed on an
  Omoda C5. The command side should work; the reported level may be wrong. Reports welcome.
- **Untested commands.** Seat heating, windshield and steering-wheel heating, air purifier,
  sunshade, rear defog, engine on / off, A/C level and quick heat come from another project's static
  decode and have not been tried on any car. Each appears only where the car's capability list says it
  has the feature (an Omoda C5 shows quick heat only).
  [Open an issue](https://github.com/thititongumpun/ha-carlinko/issues) if one works or fails.
- **T-Box firmware 2.3.1_051A01R+ (Nov 2026)** rejects plain commands; since v0.0.18 they are AES-encrypted like app 1.14.10 does (scheme from [openlinko](https://github.com/GodrezJr2/openlinko)), falling back to plain for older firmware.
- A frame the car sends while waking up (battery, range or odometer suddenly 0) is ignored and the last good reading kept. Location fixes with a shifted decimal point are repaired or skipped. Within 18° of longitude 0° (most of Europe and Africa) or within 9° of the equator (southern Thailand such as Phuket and Hat Yai, Malaysia, Singapore, Indonesia), a sudden long jump may keep showing the old location until enough time has passed to cover it.
- The API is forced to IPv4 because it misbehaves over IPv6 on some ISPs.
- **Only the Omoda C5 EV (Thailand) is verified.** Other CarLinko cars are expected to work; see [Will it work with my car?](#will-it-work-with-my-car).
- Unofficial, reverse-engineered API, not affiliated with CarLinko, Chery, Omoda, Jaecoo or Lepas. Use at your own risk; a CarLinko app update can break it.

## FAQ

[อ่านภาษาไทย](#คำถามที่พบบ่อย)

### I can see the car’s status. Why do commands fail with “No operation permission”?

The car can reject a command (reply ending in `44`) even when status updates work. Try these steps before asking the owner to share the car again. They restored control on an Omoda C5 EV.

1. In Home Assistant, go to **Settings → Devices & services → CarLinko → ⋮ → Disable**. Keep the integration installed.
2. Sign in to the CarLinko phone app with **the account Home Assistant uses**. Open the vehicle page and wait a few minutes. With the car safely parked, check whether a control works in the app.
3. **Sign out** of that account in the app before returning to Home Assistant.
4. Choose **Enable** on the same CarLinko entry. Wait for the status to update, then try the same control once in Home Assistant.

If the app also refuses the command, check the account’s permissions with the car owner. If the app works but Home Assistant still fails, [collect a debug log](#troubleshooting) and check it for personal data before sharing.

### What should I save if the error keeps coming back?

From v0.0.36, Home Assistant shows one notification per affected car when a permission refusal remains unresolved. A confirmed successful command clears it. **Before disabling or reloading CarLinko**, go to **Settings → Devices & services → CarLinko → ⋮ → Download diagnostics**. The integration counts automatic recoveries and unresolved refusals by reason, using anonymous car labels. These reset on reload. Review the file before sharing it.

### Can I prevent this error from coming back?

There’s no confirmed permanent fix for `44`. An old session can trigger it. Home Assistant tries a fresh login and retries the command once, subject to login limits. It skips this retry if it logged in less than an hour ago. A fresh login cannot grant permission to control the car.

### Why does the phone app keep signing me out?

CarLinko allows one session per account. When the phone and Home Assistant use the same account, signing in on one can sign the other out. Disabling the integration during the app test keeps it from signing back in.

### Should I use the owner account or a shared account?

Keep the owner account on the phone and [share the car with a separate account](#owner-account-or-shared-account) for Home Assistant. This avoids competing logins. Check that the shared account can send commands as well as read status.

### How do I switch accounts without losing history?

Use **Settings → Devices & services → CarLinko → ⋮ → Reconfigure** (v0.0.18 or later). Sign in with an account that has access to the same car. This keeps its entities, history and dashboards. Leave the existing integration in place.

### Why are the readings unchanged?

Home Assistant checks CarLinko every 60 seconds. A parked car may send no new data for hours. Once the car is awake and online, wait a minute. If values still look stale, check for a sign-in prompt under **Settings → Devices & services → CarLinko** and [check the logs](#troubleshooting).

### Do I need Realtime updates?

No. Realtime adds push updates alongside regular polling. It’s off by default because the connection sends the login token unencrypted over `ws://`. If enabled under **CarLinko → Configure**, **Last realtime update** shows when the last push arrived.

## คำถามที่พบบ่อย

[Read in English](#faq)

### ดูสถานะรถได้ แต่สั่งงานแล้วขึ้น “No operation permission” ทำอย่างไร?

รถอาจปฏิเสธคำสั่ง (รหัสตอบกลับลงท้ายด้วย `44`) แม้จะยังดูสถานะได้ ลองทำตามนี้ก่อนขอให้เจ้าของรถแชร์ใหม่ วิธีนี้เคยช่วยให้ Omoda C5 EV กลับมารับคำสั่งได้

1. ใน Home Assistant ไปที่ **Settings → Devices & services → CarLinko → ⋮ → Disable** เพื่อปิดชั่วคราว อย่าลบ integration
2. เข้าแอป CarLinko บนมือถือด้วย **บัญชีเดียวกับที่ Home Assistant ใช้** เปิดหน้ารถแล้วรอสักสองสามนาที เมื่อรถจอดอยู่ในที่ปลอดภัย ให้ลองสั่งงานผ่านแอป
3. **ออกจากระบบ** บัญชีนี้ในแอปก่อนกลับไปที่ Home Assistant
4. กด **Enable** ที่รายการ CarLinko เดิม รอให้สถานะรถอัปเดต แล้วลองสั่งงานเดิมอีกครั้งจาก Home Assistant

ถ้าแอปก็สั่งไม่ได้ ให้เจ้าของรถตรวจสิทธิ์ของบัญชีที่ใช้ ถ้าแอปสั่งได้แต่ Home Assistant ยังสั่งไม่ได้ ให้[เก็บบันทึกการทำงาน](https://thititongumpun.github.io/ha-carlinko/th/#help)และตรวจข้อมูลส่วนตัวก่อนส่งให้ผู้ดูแล

### ถ้าเจอรหัส 44 ซ้ำ ควรเก็บข้อมูลอะไรไว้?

ตั้งแต่ v0.0.36 เมื่อยังแก้ปัญหาสิทธิ์ไม่ได้ Home Assistant จะแจ้งเตือนแยกตามรถ และลบแจ้งเตือนเมื่อรถยืนยันว่าคำสั่งสำเร็จ **ก่อนปิดหรือโหลด CarLinko ใหม่** ให้ไปที่ **Settings → Devices & services → CarLinko → ⋮ → Download diagnostics** เพื่อเก็บจำนวนครั้งที่ระบบกู้คืนได้เองและจำนวนครั้งที่ยังสั่งงานไม่ได้แยกตามสาเหตุ ตัวนับไม่ระบุตัวรถและจะเริ่มใหม่เมื่อโหลด integration อีกครั้ง ตรวจไฟล์ก่อนแชร์เสมอ

### มีวิธีแก้ไม่ให้เกิดซ้ำอีกไหม?

ยังไม่มีวิธีที่ยืนยันได้ว่าจะแก้รหัส `44` ได้ถาวร สาเหตุหนึ่งคือเซสชันเก่า ถ้ายังไม่ถึงขีดจำกัดการล็อกอิน Home Assistant จะลองล็อกอินใหม่แล้วส่งคำสั่งซ้ำหนึ่งครั้ง แต่จะข้ามขั้นตอนนี้ถ้าเพิ่งล็อกอินไปไม่ถึงหนึ่งชั่วโมง การล็อกอินใหม่เพิ่มสิทธิ์สั่งรถให้บัญชีไม่ได้

### ทำไมแอปบนมือถือถึงหลุดจากระบบบ่อย?

CarLinko ให้ล็อกอินได้บัญชีละหนึ่งเซสชัน ถ้าใช้บัญชีเดียวกันทั้งสองฝั่ง เมื่อล็อกอินฝั่งหนึ่ง อีกฝั่งอาจหลุด การปิด integration ชั่วคราวระหว่างทดสอบช่วยไม่ให้ Home Assistant ล็อกอินกลับเอง

### ควรใช้บัญชีเจ้าของรถหรือบัญชีที่รับแชร์?

ใช้บัญชีเจ้าของรถบนมือถือ แล้ว[แชร์รถให้อีกบัญชี](https://thititongumpun.github.io/ha-carlinko/th/#account)สำหรับ Home Assistant เพื่อให้ทั้งสองฝั่งล็อกอินได้พร้อมกัน ลองสั่งงานด้วยบัญชีที่รับแชร์ด้วย เพราะบางบัญชีดูสถานะรถได้แต่สั่งงานไม่ได้

### เปลี่ยนบัญชีอย่างไรให้ประวัติยังอยู่?

ไปที่ **Settings → Devices & services → CarLinko → ⋮ → Reconfigure** (ตั้งแต่ v0.0.18) แล้วเข้าด้วยบัญชีใหม่ที่เข้าถึงรถคันเดิมได้ เอนทิตี ประวัติ และแดชบอร์ดจะยังอยู่ครบ โดยไม่ต้องลบ integration

### ทำไมข้อมูลรถไม่อัปเดต?

Home Assistant ดึงข้อมูลจาก CarLinko ทุก 60 วินาที แต่รถที่จอดอยู่อาจไม่ส่งข้อมูลใหม่หลายชั่วโมง เมื่อรถตื่นและออนไลน์แล้วให้รอหนึ่งนาที ถ้าค่ายังไม่เปลี่ยน ให้ดูว่ามีคำขอให้ล็อกอินใหม่ที่ **Settings → Devices & services → CarLinko** หรือไม่ แล้ว[ตรวจบันทึกการทำงาน](https://thititongumpun.github.io/ha-carlinko/th/#help)

### จำเป็นต้องเปิด Realtime updates ไหม?

ไม่จำเป็น เมื่อเปิดแล้ว Home Assistant จะรับข้อมูลที่รถส่งเข้ามาเพิ่มจากการดึงข้อมูลตามปกติ ค่าเริ่มต้นปิดไว้เพราะ `ws://` ส่งโทเค็นล็อกอินโดยไม่เข้ารหัส ถ้าเปิดที่ **CarLinko → Configure** แล้ว ดูเวลาที่รับข้อมูลครั้งล่าสุดได้ที่ **Last realtime update**

## Troubleshooting

For **No operation permission** (reply ending in `44`), start with the [FAQ](#faq) · [ภาษาไทย](#คำถามที่พบบ่อย).

When the car refuses a command, Home Assistant shows the car's reason instead of silently doing nothing, for example *key detected inside the car*, *no operation permission*, *door open*, *not in P* or *low charge*.

For more detail, turn on debug logging: **Settings → Devices & services → CarLinko → ⋮ → Enable debug logging**, press the control, then **Disable debug logging** to download the log. Or in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.carlinko: debug
```

Each command logs a line like `control 740100 (encrypted) -> 74010000`. The part after `->` is the car's reply: `74<cmd><state><result>`, where result `00` means done. A bare `7404` means the T-Box could not read the command frame. Every API call also logs its path and response code. Logs never contain your password or VIN; review them before posting anyway.

## Command-line testing

```bash
export CARLINKO_ACCOUNT=you@example.com CARLINKO_PASSWORD=secret CARLINKO_REGION=sea
python3 tools/cli.py status      # login, list vehicles, decoded telemetry + raw hex
python3 tools/cli.py locate      # GPS position
python3 tools/cli.py -v send 740100 # raw opcode (740100 = lock), -v prints the car's reply
python3 tools/cli.py maintain    # dealer service records, if any
python3 -m pytest tests -q       # offline unit tests (signing, telemetry decoding)
```

### Decoding unknown telemetry bytes

Roughly a third of the 73-byte blob is still unidentified. To chip away at it, capture blobs
while the car actually does something — drive, charge, run the A/C, open a window:

```bash
python3 tools/cli.py log --every 60 --out blobs.tsv   # one login, appends only when bytes change
python3 tools/blobdiff.py blobs.tsv                   # which undecoded bytes moved, and to what
```

`log` holds a single session on purpose: CarLinko allows one session per account, so a cron job
that re-logs-in every run would keep signing the phone app out. Ctrl-C to stop.

A byte that tracks something you did is worth decoding; one that never moves across a varied
capture is not telemetry.

## Development

```bash
pnpm install && pnpm build   # rebuilds custom_components/carlinko/www/carlinko-card.js from src/
node --test src/logic.test.ts
```

## Credits

API reverse engineering by [GodrezJr2/j5-ev-dashboard](https://github.com/GodrezJr2/j5-ev-dashboard) and
[elad-bar/ha-carlinko](https://github.com/elad-bar/ha-carlinko). Vehicle renders are served from CarLinko's own CDN.
