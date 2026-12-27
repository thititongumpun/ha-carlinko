// English copy. Every fact here comes from README.md; th.ts mirrors this shape.
// Strings may contain trusted inline HTML (<code>, <strong>, <a>) and are rendered with set:html.
const issues = 'https://github.com/thititongumpun/ha-carlinko/issues';

export default {
  lang: 'en',
  title: 'ha-carlinko · CarLinko cars in Home Assistant',
  description:
    'Unofficial Home Assistant integration for Omoda, Jaecoo, Lepas and Chery cars managed by the CarLinko app: battery, charging, tyres, door lock, A/C and remote controls.',
  skip: 'Skip to content',
  navLabel: 'Sections',
  nav: [
    ['compat', 'Compatibility'],
    ['features', 'Features'],
    ['automations', 'Automations'],
    ['install', 'Install'],
    ['configure', 'Configure'],
    ['card', 'Card'],
    ['entities', 'Entities'],
    ['faq', 'FAQ'],
    ['help', 'Caveats'],
  ],
  toggle: { label: 'ไทย', lang: 'th', title: 'อ่านเป็นภาษาไทย' },
  copy: 'Copy',
  copied: 'Copied',

  hero: {
    title: 'Your CarLinko car, as Home Assistant entities.',
    lede:
      'Battery, charging, tyres, door lock, A/C and remote controls for <strong>Omoda</strong>, <strong>Jaecoo</strong>, <strong>Lepas</strong> and <strong>Chery</strong> cars managed by the CarLinko app. Sign in with your CarLinko account; the car shows up as a normal device with a ready-made Lovelace card.',
    primary: 'Install from Marketplace',
    secondary: 'View on GitHub',
    facts: ['Home Assistant 2025.1+', 'No extra Python dependencies', 'English and Thai'],
    unofficial: 'Unofficial. Not made, endorsed or supported by CarLinko, Chery, Omoda, Jaecoo or Lepas.',
  },
  hud: {
    caption: 'Demo values. The entity IDs are the ones the integration creates.',
    demo: 'demo',
    charging: 'Charging',
    battery: 'battery',
    range: 'range',
    power: 'charging power',
    remaining: 'time remaining',
    locked: 'Locked',
    lock: 'door lock',
    tyres: 'tyres',
    fl: 'FL', fr: 'FR', rl: 'RL', rr: 'RR',
  },

  compat: {
    title: 'Will it work with my car?',
    intro:
      'If your car is managed through the CarLinko app, it is worth trying. The integration talks to the app’s account API, not to any one model, so it supports whatever CarLinko supports: cars sold as Omoda, Jaecoo, Lepas or Chery across Thailand, Malaysia, Indonesia, Vietnam, UAE, Uzbekistan, South Africa and elsewhere.',
    head: ['Car', 'Status', 'What that means'],
    rows: [
      ['Omoda C5 EV (Thailand)', 'Verified', 'Developed and tested against daily. Everything the README describes is confirmed on this car.'],
      ['Jaecoo J5', 'Partly confirmed', 'Lock/unlock, windows, tailgate and stop-charging confirmed by an upstream contributor.'],
      ['Lepas L6', 'Expected', 'Runs on the CarLinko app (owner-confirmed). Not yet tested with this integration. Reports welcome.'],
      ['Other Chery, Omoda, Jaecoo and Lepas models on CarLinko', 'Expected', 'Untested. Reports welcome.'],
    ],
    caveat:
      'On another model, expect the core telemetry to work and some decoded fields to be wrong or missing. The 73-byte telemetry blob is reverse-engineered and roughly a third of it is still unidentified, so model-specific fields (A/C temperature, tyre pressure on cars with indirect TPMS) may read nonsense or stay unknown.',
    ask: `Tried it on another car? <a href="${issues}">Open an issue</a> with the model and what did or did not work, including “it just worked”. That is the only way this list grows.`,
  },

  features: {
    title: 'What you get',
    intro: 'Everything the CarLinko app shows, as entities you can chart, automate and put on a dashboard.',
    items: [
      ['Telemetry', 'Every 60 s: battery %, range, odometer, speed, 12 V battery, consumption, WLTC range.'],
      ['Charging', 'Status, AC/DC mode, power, time remaining, plugged-in and charging flags, plus an estimated charge target.'],
      ['Tyres', 'Pressure and temperature for all four corners, decoded from the telemetry blob. No extra request.'],
      ['Body', 'Door lock, each of the four doors, tailgate, windows, sunroof, A/C, high-voltage (car on) state, cloud online.'],
      ['Controls', 'Lock / unlock, A/C on / off, temperature and level, defog, rear defog, quick cool, quick heat, seat ventilation and heating, windshield and steering-wheel heating, air purifier, sunshade, engine on / off (plug-in hybrids), windows open / close / vent, tailgate, sunroof, find car, stop charging.'],
      ['Only what your car has', 'The account API publishes a per-model capability list and every optional entity is gated on it: no sunroof cover on a car without a sunroof.'],
      ['Location', 'GPS device tracker every 15 min with a street address (OpenStreetMap fallback). Works even if your app build has no map screen.'],
      ['Service reminder', 'Set last service odometer and date on the device page; get km and days until service, and an overdue state.'],
      ['Sessions', 'Token persisted across restarts (CarLinko allows one session per account), automatic re-login (at most 6 an hour, so a fault cannot get the account blocked), re-auth flow.'],
      ['Vehicle image', 'The CDN render of your exact car, as an <code>image</code> entity.'],
    ],
    shots: [
      ['charging-now.png', 1440, 1000, 'The CarLinko card while the car AC-charges: state Charging, 6.2 kW, 4 hr 17 min left, and a Stop charging button.', 'Charging: live power, time left and a stop button.'],
      ['charging.png', 1440, 1000, 'A Home Assistant dashboard in Thai with the CarLinko card, door, A/C and window controls, and a 24-hour battery and charging power chart.', 'Thai dashboard: card, controls and a 24-hour battery chart.'],
      ['12vandspeed.png', 542, 470, 'History charts of 12 V battery voltage and speed.', '12 V battery and speed history.'],
    ],
  },

  automations: {
    title: 'Automations',
    intro:
      'The car is just entities, so anything Home Assistant can do with a sensor works here. Replace <code>CAR</code> with your car’s entity prefix (the device is named after its licence plate) and <code>YOUR_PHONE</code> with your notify target.',
    items: [
      ['Service reminder', 'From the README', 'Fires a month ahead, at 1,000 km to go, and again when overdue. Set <strong>Last service odometer</strong> and <strong>Last service date</strong> on the device page first; intervals default to 20,000 km / 365 days.', 'serviceReminder'],
      ['Charging finished', 'Example', 'Notifies when charging stops while the cable is still connected, with battery and range.', 'chargeDone'],
      ['Left unlocked', 'Example', 'Notifies if the car has been unlocked for ten minutes with the high-voltage system off.', 'leftUnlocked'],
    ],
  },

  install: {
    title: 'Install',
    hacs: 'Marketplace (Home Assistant 2026.11+)',
    hacsSteps: [
      'Open <strong>Settings → Marketplace → Add from link</strong>. Custom repositories ask for a one-time GitHub sign-in.',
      'Enter this repository:',
      'Open <strong>CarLinko</strong> and select <strong>Install</strong>. The setup flow opens straight away, no restart.',
    ],
    hacsLegacy: 'On Home Assistant before 2026.11, use HACS instead: <strong>Integrations → ⋮ → Custom repositories</strong>, same URL, category <strong>Integration</strong>, then restart.',
    manual: 'Manual',
    manualSteps: [
      'Copy <code>custom_components/carlinko</code> from the repository into <code>config/custom_components/</code>.',
      'Restart Home Assistant.',
    ],
  },

  configure: {
    title: 'Configure',
    intro: 'Go to <strong>Settings → Devices &amp; services → Add integration → CarLinko</strong>. Each vehicle on the account becomes a device named after its licence plate.',
    head: ['Field', 'Value'],
    fields: [
      ['Account', 'E-mail or phone registered in the CarLinko app'],
      ['Password', 'Your CarLinko password'],
      ['Region', '<code>sea</code> for Thailand / Malaysia / Indonesia (default)'],
    ],
    regionsLabel: 'Other regions',
    regions: ['ap', 'emea', 'me', 'naf', 'saf', 'sam', 'uzb', 'vn'],
    accountTitle: 'Owner account or shared account',
    accountIntro:
      'Keep the owner account on your phone and share the car with a separate account for Home Assistant. CarLinko allows <strong>one session per account</strong>. Separate accounts avoid competing logins. After the November 2026 T-Box update, an older share on an Omoda C5 EV still allowed status checks, but the car refused commands.',
    accountOutro:
      'For <em>No operation permission</em>, <a href="#faq">try the phone app test</a> first. If the shared account also fails in the app, check its permissions. If needed, disable the integration again and have the owner remove and renew the share while the car is awake and online. Accept the invitation with the shared account, wait a few minutes, then sign out of that account on the phone before enabling the integration again. If only the owner account can send commands, you can switch to it, but the phone may be signed out.',
    reconfTitle: 'Switching accounts',
    reconf:
      '<strong>Settings → Devices &amp; services → CarLinko → ⋮ → Reconfigure</strong> (v0.0.18+) and sign in with the other account. Entities, history and dashboards are kept.',
    realtimeTitle: 'Realtime updates (optional)',
    realtime: [
      'Turn it on in <strong>Settings → Devices &amp; services → CarLinko → Configure</strong> with the <strong>Realtime updates</strong> toggle. Saving reloads the integration.',
      'It runs <strong>alongside the 60 s poll</strong>. Polling stays the source of truth.',
      '<strong>The connection is not encrypted.</strong> CarLinko serves the socket over <code>ws://</code>, so your login token travels in plain text. That is why it is off by default.',
      'The socket <strong>never logs in by itself</strong>. It reuses the token that polling keeps fresh. If the token is refused, it waits and reconnects later.',
      'While it is on, a diagnostic sensor <strong>Last realtime update</strong> (<code>last_push</code>) shows when the last push arrived.',
      'A parked car may push nothing for hours; that is normal. The socket reconnects after 60 min of silence.',
    ],
  },

  card: {
    title: 'Lovelace card',
    intro:
      '<code>custom:carlinko-card</code> shows the car image, battery ring, range, state, quick actions, distance driven today / week / month, efficiency and a tyre grid.',
    steps: [
      'Add the resource once: <strong>Settings → Dashboards → ⋮ → Resources</strong>, type <strong>JavaScript module</strong>:',
      'Then add the card:',
    ],
    more:
      'Options, a sections-view example and a full Thai dashboard (Mushroom + ApexCharts) are in <a href="https://github.com/thititongumpun/ha-carlinko/blob/main/docs/card.md">docs/card.md</a> and <a href="https://github.com/thititongumpun/ha-carlinko/blob/main/docs/dashboard-th.yaml">docs/dashboard-th.yaml</a>.',
    shots: [
      ['card.mp4', 460, 1080, 'The carlinko-card loading: car image, 78 % battery ring and charge bar, 327 km range, Parked, quick action buttons, distance driven, efficiency and four tyre readings.', 'The card on a real Omoda C5 EV.'],
      ['dashboard.png', 860, 2600, 'The full Thai dashboard example with charging, controls and history charts.', 'The Thai dashboard example.'],
    ],
  },

  entities: {
    title: 'Entities',
    intro: 'Optional entities only appear when your car’s capability list says it has the feature.',
    head: ['Platform', 'Entities'],
    rows: [
      ['Sensor', 'battery, range, odometer, speed, 12 V battery voltage, energy consumption (negative while regenerating), rated range (WLTC), charging power, charging time remaining, charging status, charging mode, charge target (estimated), A/C target temperature, distance until service, days until service, next service, tyre pressure ×4, tyre temperature ×4, tyre status ×4 (indirect TPMS only); engine RPM on plug-in hybrids'],
      ['Binary sensor', 'charging, cable connected, door open (any), driver / passenger / rear-left / rear-right door, tailgate open, air conditioning, A/C compressor, high-voltage system (car on), online'],
      ['Lock', 'door lock'],
      ['Switch', 'air conditioning, defog, rear window defog, windshield heating, steering-wheel heating, air purifier, sunshade (on = open), engine (plug-in hybrids)'],
      ['Number', 'A/C temperature (15–31 °C, cars that report <code>SetTemperature</code>), service settings'],
      ['Select', 'seat ventilation and seat heating, per seat (off / level 1–3); A/C level (low / high)'],
      ['Cover', 'windows, tailgate, sunroof (open / close / tilt)'],
      ['Button', 'find car, vent windows, quick cool, quick heat, stop charging'],
      ['Device tracker', 'location (+ <code>address</code> attribute)'],
      ['Image', 'vehicle image'],
      ['Number (config)', 'last service odometer, service interval km, service interval days, charge estimate calibration'],
      ['Date (config)', 'last service date'],
    ],
    tyres:
      'Tyre pressure is stored in kPa (<code>raw × 1.375</code>, about 0.2 psi per count); set the unit to psi per entity if you prefer. The card rates each tyre against the average of the reporting corners: amber below 95 %, red below 90 %.',
  },

  faq: {
    title: 'Frequently asked questions',
    items: [
      {
        question: 'I can see the car’s status. Why do commands fail with “No operation permission”?',
        answer: 'The car can reject a command (reply ending in <code>44</code>) even when status updates work. Try these steps before asking the owner to share the car again. They restored control on an Omoda C5 EV.',
        steps: [
          'In Home Assistant, go to <strong>Settings → Devices &amp; services → CarLinko → ⋮ → Disable</strong>. Keep the integration installed.',
          'Sign in to the CarLinko phone app with <strong>the account Home Assistant uses</strong>. Open the vehicle page and wait a few minutes. With the car safely parked, check whether a control works in the app.',
          '<strong>Sign out</strong> of that account in the app before returning to Home Assistant.',
          'Choose <strong>Enable</strong> on the same CarLinko entry. Wait for the status to update, then try the same control once in Home Assistant.',
        ],
        followUp: 'If the app also refuses the command, check the account’s permissions with the car owner. If the app works but Home Assistant still fails, <a href="#help">collect a debug log</a> and check it for personal data before sharing.',
      },
      {
        question: 'What should I save if the error keeps coming back?',
        answer: 'From v0.0.36, Home Assistant shows one notification per affected car when a permission refusal remains unresolved. A confirmed successful command clears it. <strong>Before disabling or reloading CarLinko</strong>, go to <strong>Settings → Devices &amp; services → CarLinko → ⋮ → Download diagnostics</strong>. The integration counts automatic recoveries and unresolved refusals by reason, using anonymous car labels. These reset on reload. Review the file before sharing it.',
      },
      {
        question: 'Can I prevent this error from coming back?',
        answer: 'There’s no confirmed permanent fix for <code>44</code>. An old session can trigger it. Home Assistant tries a fresh login and retries the command once, subject to login limits. It skips this retry if it logged in less than an hour ago. A fresh login cannot grant permission to control the car.',
      },
      {
        question: 'Why does the phone app keep signing me out?',
        answer: 'CarLinko allows one session per account. When the phone and Home Assistant use the same account, signing in on one can sign the other out. Disabling the integration during the app test keeps it from signing back in.',
      },
      {
        question: 'Should I use the owner account or a shared account?',
        answer: 'Keep the owner account on the phone and <a href="#account">share the car with a separate account</a> for Home Assistant. This avoids competing logins. Check that the shared account can send commands as well as read status.',
      },
      {
        question: 'How do I switch accounts without losing history?',
        answer: 'Use <strong>Settings → Devices &amp; services → CarLinko → ⋮ → Reconfigure</strong> (v0.0.18 or later). Sign in with an account that has access to the same car. This keeps its entities, history and dashboards. Leave the existing integration in place.',
      },
      {
        question: 'Why are the readings unchanged?',
        answer: 'Home Assistant checks CarLinko every 60 seconds. A parked car may send no new data for hours. Once the car is awake and online, wait a minute. If values still look stale, check for a sign-in prompt under <strong>Settings → Devices &amp; services → CarLinko</strong> and <a href="#help">check the logs</a>.',
      },
      {
        question: 'Do I need Realtime updates?',
        answer: 'No. Realtime adds push updates alongside regular polling. It’s off by default because the connection sends the login token unencrypted over <code>ws://</code>. If enabled under <strong>CarLinko → Configure</strong>, <strong>Last realtime update</strong> shows when the last push arrived.',
      },
    ],
  },

  help: {
    title: 'Caveats',
    caveats: [
      '<strong>One session per account.</strong> Signing in from Home Assistant can sign the phone app out and vice versa. The token is stored, so restarts don’t re-login. A shared account avoids this.',
      '<strong>Static-decode commands.</strong> A/C on/off, defog, quick cool, seat vent, find car and sunroof opcodes come from the app’s decompiled code and are not yet confirmed on every car. Lock/unlock, windows, tailgate and stop-charging are runtime-confirmed (Omoda C5 EV, Jaecoo J5).',
      '<strong>A/C temperature</strong> is runtime-confirmed on the Omoda C5 EV. The Jaecoo J5 and Tiggo 7 encode it differently, so there the slider is likely refused or shows the wrong value.',
      '<strong>Tyre pressure</strong> needs direct TPMS. Cars with indirect TPMS report no data and the entities stay unknown.',
      '<strong>Seat ventilation and quick cool</strong> are gated on the capability list, but the reported seat level may be wrong on an Omoda C5. The command side should work.',
      '<strong>Untested commands.</strong> Seat heating, windshield and steering-wheel heating, air purifier, sunshade, rear defog, engine on / off, A/C level and quick heat come from another project’s static decode and have not been tried on any car. Each appears only where the car’s capability list says it has the feature (an Omoda C5 shows quick heat only). Open an issue if one works or fails.',
      '<strong>T-Box firmware 2.3.1_051A01R+ (Nov 2026)</strong> rejects plain commands. Since v0.0.18 they are AES-encrypted like the app does, falling back to plain for older firmware.',
      'A frame the car sends while waking up (battery, range or odometer suddenly 0) is ignored and the last good reading kept. Location fixes with a shifted decimal point are repaired or skipped. Within 18° of longitude 0° (most of Europe and Africa) or within 9° of the equator (southern Thailand such as Phuket and Hat Yai, Malaysia, Singapore, Indonesia), a sudden long jump may keep showing the old location until enough time has passed to cover it.',
      'The API is forced to IPv4 because it misbehaves over IPv6 on some ISPs.',
    ],
    troubleTitle: 'Troubleshooting',
    trouble: [
      'When the car refuses a command, Home Assistant shows the car’s reason instead of silently doing nothing, for example <em>key detected inside the car</em>, <em>no operation permission</em>, <em>door open</em>, <em>not in P</em> or <em>low charge</em>.',
      'For <strong>No operation permission</strong> (reply ending in <code>44</code>), <a href="#faq">try the steps in the FAQ</a> before sharing the car again.',
      'For detail, use <strong>Settings → Devices &amp; services → CarLinko → ⋮ → Enable debug logging</strong>, press the control, then <strong>Disable debug logging</strong> to download the log. Or in <code>configuration.yaml</code>:',
    ],
    logNote:
      'Each command logs a line like <code>control 740100 (encrypted) -&gt; 74010000</code>; result <code>00</code> means done. Logs never contain your password or VIN; review them before posting anyway.',
  },

  footer: {
    disclaimer:
      '<strong>Unofficial and unaffiliated.</strong> This project is not made, endorsed or supported by CarLinko, Chery, Omoda, Jaecoo or Lepas. It talks to a reverse-engineered private API; an app update can break it at any time. Use at your own risk.',
    credits:
      'API reverse engineering by <a href="https://github.com/GodrezJr2/j5-ev-dashboard">GodrezJr2/j5-ev-dashboard</a> and <a href="https://github.com/elad-bar/ha-carlinko">elad-bar/ha-carlinko</a>. Command encryption scheme from <a href="https://github.com/GodrezJr2/openlinko">openlinko</a>. Vehicle renders are served from CarLinko’s own CDN.',
    links: [
      ['Source', 'https://github.com/thititongumpun/ha-carlinko'],
      ['Releases', 'https://github.com/thititongumpun/ha-carlinko/releases'],
      ['Issues', issues],
    ],
  },
};
