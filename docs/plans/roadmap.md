# Roadmap

Status: 1.10.1 released (2027-01-01: the bot waits for a radio that's still starting, and no longer silences one that restarts; 1.10.0 the same day: an hourly internet check that messages the admins, and `internet` to check and reset the connection; 1.9.0 on 2026-12-11: the console makes and joins private channels, records and pins team channels (`[[teams]]`), keeps contact details, messages from the map, filters it and shows repeaters, and makes conversations easier to read; 1.8.0 the same day: `meshup`, `meshdown` and `meshlog`, and county names on hover on the map; 1.7.0 the same day: `forecast` and `verse`, with an offline Bible, for anyone, and `shutdown` for admins; 1.6.0 on 2026-12-04: the console runs the radio, with admin buttons, and has check-ins on a channel and an offline map with cross streets; 1.5.0 on 2026-12-03: the console sends as the node, with contacts, favorites and tabs; 1.4.1 on 2026-12-02: `wx` gives alert end times, most severe first, feels like, humidity, poor visibility and the forecast; 1.3.0 on 2026-12-01: a read-only console of the radio's conversations; 1.2.0 on 2026-11-30: `wx` for anyone and `status` for admins; 1.1.0 and 1.0.0 on 2026-11-23): weather alerts on the Public channel, or
one you pick ([simplify.md](simplify.md)); next, NOAA Weather Radio (item 19)
· Updated 2027-01-01

## Where things stand

Mesh Contingency's main job is posting National Weather Service alerts for
the counties you list to MeshCore's Public channel (or one you pick). Its
admins can post there too (`alert`), test it (`testalert`), advert the node
(`advert`), see how it's doing (`status`), check and reset its internet (`internet`) and stop it (`shutdown`); anyone
can ask it for the weather (`wx`, `forecast`) or a Bible verse (`verse`). On its own computer, `mesh-contingency-console` shows the
radio's conversations and contacts in a browser (1.3.0), sends
messages as the node (1.5.0), and runs the radio, with check-ins on a
channel shown on an offline map of the counties (1.6.0). The command machinery is its own library,
`packages/mesh-commands`.

Everything earlier versions had is kept on the tag `archive/full-system` and
the branch `archive/full` (commit 344769a). That covers:
- users, the mailbox and email;
- check-ins, the node watch and backups (`wx` came back in 1.2.0, `verse` in 1.7.0);
- the full web and remote consoles (a local console came back in 1.3.0),
  the phone and desktop apps;
- items 1–18 and 20 of the old roadmap, with their plans and field-test
  results.

`git show archive/full:docs/plans/roadmap.md` shows the old roadmap.

| # | What | Status |
|---|---|---|
| 21 | Cut the system down to weather alerts on Public, plus the `mesh-commands` library | done: #143–#153, the wiki, released as 1.0.0; `[alerts] channel` added on the way (#153) |
| 22 | Commands after 1.0: `advert` (1.1.0), `wx` for anyone and `status` for admins (1.2.0), more in `wx` (1.4.1), `forecast` and `verse` for anyone and `shutdown` for admins (1.7.0) | done: #155, #157, #158, #163, #165, #174, #175; `status` tried from an admin radio 2026-11-30, the new `wx` 2026-12-02, `forecast` 2026-12-04. Left: `verse` and `shutdown` from a real radio |
| 23 | A console of the radio's conversations on 127.0.0.1: read-only (1.3.0), then sending, contacts, favorites and tabs (1.5.0), then the radio panel, admin buttons, check-ins on `[checkins] channel` and an offline map with cross streets (1.6.0) | done: #161, #167, #169, #170, released as 1.3.0, 1.5.0 and 1.6.0; running on the node since 2026-12-01. Left: check a favorite starred in the console shows in the MeshCore app. A check-in and `checkout` on #contingency-comm from a real radio passed 2026-12-04 |
| 24 | Hourly internet check that messages the admins, `internet` and `internet reset`, and the internet in `status` | done: released as 1.10.0. `internet`, `status` and `internet reset` tried from an admin radio 2027-01-01. Left: the messages in a real outage, and the reset with nobody logged in |
| 19 | Alerts from NOAA Weather Radio (SAME headers), with no internet | planned: [weather-radio.md](weather-radio.md); the receiver settled (RTL-SDR Blog V4, ordered 2026-11-19); the other decisions left |
| 9 | Field testing on real radios | paused, waiting on more radios. Its checks are for the old system and on the archive branch; the 1.0 checks are below |

## Checks on the node

These are tried on the live node after a release:
- **Reboot:** reboot without logging in. The service starts by itself, and
  `help` from an admin radio is answered.
- **Lost radio:** unplug the radio while the bot runs. Expect
  `Lost the radio (...); stopping.`, `No serial device found` every 30 s,
  then `Connected to ...` within about 45 s of plugging it back in, perhaps
  after `The radio isn't answering yet; waiting ...`.
- **A radio on its own USB** (`/dev/ttyACM*`) connects, and again after the
  bot restarts (1.10.1 was tried only on a CP2102 radio).
- **Weekly test:** the Wednesday 17:00 test arrives on Public on another
  radio, followed by the counties.
- **`alert` and `testalert`** from an admin radio arrive on Public.
  `alert` from any other radio gets `unrecognized user or function`.
- **`status`** from an admin radio comes back in one or two messages, with
  the radio's model, uptime and battery (done for 1.2.0, 2026-11-30).
- **`wx`** with a zipcode and with a county, from an admin radio and from a
  radio that is only a contact, gets the weather there.
- **`verse`** and `verse john 3:16` get a verse. **`shutdown confirm`** from
  an admin radio is answered, then the bot stops and stays stopped until
  `meshup` (or `systemctl --user start mesh-contingency`).
- **An outage:** turn off the router for over an hour. Each admin gets one
  `internet: down` message, and `internet: back up` at the check after it's on.
- **`internet reset`** with nobody logged in at the node, after adding the
  polkit rule in the README, answers that the connection was reset.
- **A real NWS alert** for a watched county arrives on Public once, and
  isn't posted again after a restart.

## Next: NOAA Weather Radio (item 19)

The automatic alerts stop when the node loses the internet. So the node will
also listen to the local NOAA Weather Radio station:
- An RTL-SDR dongle and `multimon-ng` decode each warning's SAME header:
  the event, the counties, and how long it's valid.
- The bot posts the alerts for the `[alerts]` counties to Public.
- Each alert is posted once, whichever of NWR and the NWS API reports it
  first.

The headers have no details (those are spoken); speech-to-text would be a
later, separate step. The plan, its open decisions and its PRs are in
[weather-radio.md](weather-radio.md).
