# NS Reisalarm (NS Travel Alert) for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/poudenes/NS-Integration-Delay-HA/actions/workflows/validate.yml/badge.svg)](https://github.com/poudenes/NS-Integration-Delay-HA/actions/workflows/validate.yml)
[![GitHub release](https://img.shields.io/github/v/release/poudenes/NS-Integration-Delay-HA)](https://github.com/poudenes/NS-Integration-Delay-HA/releases)

A custom integration that checks your Dutch railway (NS) route for delays and
disruptions shortly before an appointment in your calendar, and sends a push
notification to the Home Assistant Companion app on your phone.

For each **route** you configure:

| Setting | Example |
|---|---|
| Departure station → arrival station | `ASDZ` → `UT`, `UT` → `RTD` |
| Calendar | `calendar.work` |
| Check before | every appointment / first appointment of the day / last appointment of the day |
| Minutes before the check moment | `60` |
| Who gets the notification (Companion app) | `mobile_app_my_phone` (multiple allowed) |
| Keyword (optional) | `office` → only appointments containing that word |
| Report delays from (min) | `3` |
| Number of trains to check | `3` |
| Keep checking until the check moment | off |
| Also notify when everything is fine | off |

## Check before

With appointments **10:00–13:00** and **14:00–15:00** on one day, and 60 minutes:

| Option | Checked at | Useful for |
|---|---|---|
| Every appointment (start) | 09:00 and 13:00 | each appointment separately |
| First appointment of the day (start) | 09:00 | the outward journey |
| Last appointment of the day (end) | 14:00 (60 min before 15:00) | the journey home |

Tip: create two routes on the same calendar for the outward and return journey, e.g.
`ASDZ → UT` with *first appointment* and `UT → ASDZ` with *last appointment*.

## How it works

1. Every minute the integration reads the selected calendar of each route (`calendar.get_events`).
2. When the check moment (start or end of the appointment, see above) is less than
   *X minutes* away, it asks NS for the next trains on the route.
   All-day appointments are ignored.
3. If a train is cancelled, disrupted (outage, maintenance, replacement transport,
   transfer not possible) or delayed beyond the threshold, a push notification is sent
   to the selected phones (iOS *time-sensitive*, Android *high priority*).
4. By default that is the only check: if there was no problem X minutes before, you
   get no notification for that appointment. If Home Assistant was not running at
   that moment, the check still runs up to 10 minutes late; after that it is skipped.
5. With **Keep checking until the check moment** turned on, the route is checked
   again every 5 minutes until the check moment. If a problem appears later, or is
   resolved, you get an update. Notifications for a route replace each other (same `tag`).

Notifications follow the language of Home Assistant: Dutch when Home Assistant is set
to Dutch, English otherwise. NS messages (such as disruption texts) are requested in
the same language. Example:

```
🚆 Delay: ASDZ → UT
Appointment: Team meeting at 10:00
08:58 → 09:17 (departure +6), platform 2
09:13 → 09:32, platform 2
Signal failure between Amsterdam Zuid and Utrecht
```

## Entities per route

Each route becomes a device with:

- `sensor.<route>_status`: `ok`, `delayed`, `disrupted`, `cancelled`, `unknown` or `error`.
  Its attributes show the next appointment (`next_appointment`), when the next check runs
  (`next_check`), the checked trains and the NS messages.
- `sensor.<route>_delay`: the largest delay in minutes.
- `button.<route>_check_now`: check now and send the result to the phones.

Action `ns_travel_alert.check_route` (target: a status sensor, optional `send_notification: true`).

The configuration screens, entity names and notifications are available in English and Dutch.

## Installation

### HACS (recommended)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=poudenes&repository=NS-Integration-Delay-HA&category=integration)

1. HACS → ⋮ → **Custom repositories** → `https://github.com/poudenes/NS-Integration-Delay-HA`, type **Integration**.
2. Search for **NS Reisalarm** and click **Download**.
3. Restart Home Assistant.

### Manual

Copy `custom_components/ns_travel_alert` to `config/custom_components/` and restart Home Assistant.

### Setup

1. Request a free API key at <https://apiportal.ns.nl> and subscribe to the
   **Ns-App** product (it includes the Reisinformatie API). You need the *Primary key*.
2. *Settings → Devices & services → Add integration → NS Reisalarm*, and enter the key.
3. On the integration page: **Add route** (⋮ on a route → *Reconfigure* to change it).

Requires Home Assistant **2025.8** or newer (config subentries).

## Station codes

NS abbreviations, e.g. `ASD` Amsterdam Centraal, `ASDZ` Amsterdam Zuid, `UT` Utrecht Centraal,
`RTD` Rotterdam Centraal, `GVC` Den Haag Centraal, `EHV` Eindhoven Centraal, `SHL` Schiphol Airport.
The code is checked with NS when you save the route.

## Disclaimer

This is not an official NS integration and is not affiliated with or endorsed by NS.
Travel information comes from the public NS Reisinformatie API.
