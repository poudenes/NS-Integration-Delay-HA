# NS Reisalarm voor Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/poudenes/NS-Integration-Delay-HA/actions/workflows/validate.yml/badge.svg)](https://github.com/poudenes/NS-Integration-Delay-HA/actions/workflows/validate.yml)
[![GitHub release](https://img.shields.io/github/v/release/poudenes/NS-Integration-Delay-HA)](https://github.com/poudenes/NS-Integration-Delay-HA/releases)

Custom integratie die vóór een afspraak in je agenda controleert of er vertraging
of een verstoring is op je treinroute, en dat pusht naar de Home Assistant app
op je telefoon.

Per **route** stel je in:

| Instelling | Voorbeeld |
|---|---|
| Vertrekstation → aankomststation | `ASDZ` → `UT`, `UT` → `RTD` |
| Agenda | `calendar.werk` |
| Controleren voor | elke afspraak / eerste afspraak van de dag / laatste afspraak van de dag |
| Minuten vóór het controlemoment | `60` |
| Wie krijgt de melding (HA app) | `mobile_app_iphone_peter` (meerdere mogelijk) |
| Trefwoord (optioneel) | `kantoor` → alleen afspraken met dat woord |
| Vertraging vanaf (min) | `3` |
| Aantal treinen controleren | `3` |
| Ook melden als alles goed is | uit |

## Controleren voor

Heb je op een dag de afspraken **10:00–13:00** en **14:00–15:00**, met 60 minuten:

| Keuze | Gecontroleerd om | Handig voor |
|---|---|---|
| Elke afspraak (start) | 09:00 en 13:00 | elke afspraak apart |
| Eerste afspraak van de dag (start) | 09:00 | de heenreis |
| Laatste afspraak van de dag (einde) | 14:00 (60 min vóór 15:00) | de terugreis |

Tip: maak voor heen en terug twee routes, bijv. `ASDZ → UT` met *eerste afspraak* en
`UT → ASDZ` met *laatste afspraak*, op dezelfde agenda.

## Hoe het werkt

1. Elke minuut leest de integratie per route de gekozen agenda (`calendar.get_events`).
2. Zodra het controlemoment (start of einde van de afspraak, zie hierboven) binnen
   *X minuten* is, vraagt hij bij de NS de eerstvolgende treinen op de route op.
   Hele-dag-afspraken worden overgeslagen.
3. Is een trein vervallen, verstoord (storing, werkzaamheden, vervangend vervoer,
   overstap niet mogelijk) of vertraagd boven de drempel, dan gaat er een push naar
   de gekozen telefoons (iOS *time-sensitive*, Android *high priority*).
4. Tot het controlemoment wordt de route elke 5 minuten opnieuw gecontroleerd.
   Ontstaat er later alsnog een probleem, of is het opgelost, dan krijg je een
   update. Meldingen per route vervangen elkaar (zelfde `tag`).

Voorbeeldmelding:

```
🚆 Vertraging: ASDZ → UT
Afspraak: Overleg team om 10:00
08:58 → 09:17 (vertrek +6), spoor 2
09:13 → 09:32, spoor 2
Seinstoring tussen Amsterdam Zuid en Utrecht
```

## Entiteiten per route

Elke route wordt een apparaat met:

- `sensor.<route>_status` — `ok`, `delayed`, `disrupted`, `cancelled`, `unknown`, `error`;
  attributen met de volgende afspraak, wanneer gecontroleerd wordt, treinen en meldingen.
- `sensor.<route>_vertraging` — grootste vertraging in minuten.
- `button.<route>_nu_controleren` — controleer nu en stuur het resultaat naar de telefoons.

Actie `ns_travel_alert.check_route` (doel: een statussensor, optioneel `send_notification: true`).

## Installatie

### Via HACS (aanbevolen)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=poudenes&repository=NS-Integration-Delay-HA&category=integration)

1. HACS → ⋮ → **Aangepaste repositories** → `https://github.com/poudenes/NS-Integration-Delay-HA`, type **Integratie**.
2. Zoek **NS Reisalarm** en klik op **Downloaden**.
3. Herstart Home Assistant.

### Handmatig

Kopieer `custom_components/ns_travel_alert` naar `config/custom_components/` en herstart Home Assistant.

### Instellen

1. Vraag een gratis API-sleutel aan op <https://apiportal.ns.nl> en abonneer je op
   het product **Ns-App** (bevat de Reisinformatie API). Je hebt de *Primary key* nodig.
2. *Instellingen → Apparaten & diensten → Integratie toevoegen → NS Reisalarm*, vul de sleutel in.
3. Op de integratiepagina: **Route toevoegen** (⋮ bij een route → *Wijzigen* om aan te passen).

Vereist Home Assistant **2025.8** of nieuwer (config-subentries).

## Stationscodes

NS-afkortingen, bijv. `ASD` Amsterdam Centraal, `ASDZ` Amsterdam Zuid, `UT` Utrecht Centraal,
`RTD` Rotterdam Centraal, `GVC` Den Haag Centraal, `EHV` Eindhoven Centraal, `SHL` Schiphol Airport.
De code wordt bij het opslaan bij de NS gecontroleerd.

## Disclaimer

Dit is geen officiële NS-integratie en is niet verbonden aan of goedgekeurd door NS.
De reisinformatie komt uit de openbare NS Reisinformatie API.
