# Changelog

What changed in each release of mesh-contingency. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) (before 1.0, a minor version could
change how the bot is configured).

## [Unreleased]

## [1.10.1] - 2027-01-01

### Fixed
- A radio on a USB-to-serial adapter chip (such as a CP2102) no longer
  goes silent when it restarts with the bot connected. The bot held the
  port's DTR line on, which to these boards is the PRG button held down.
- Starting with a radio that's still starting itself: the bot waits up to 15
  seconds for it to answer, and only then tries restarting it. It used to do
  that after 2 seconds, and give up after 2 more.
- A radio that goes quiet while the bot starts stops the bot, so the service
  starts it again after 30 s. It used to run on without channels, and say
  there was "no free channel slot" and to delete one.

## [1.10.0] - 2027-01-01

### Added
- The bot checks the internet when it starts and every hour, and messages
  the admins when it's down and when it's back. It's on unless you set
  `[internet] every_hours = 0`.
- `internet` (admins): check the internet now; `internet reset` takes the
  connection down and back up, through NetworkManager, to try to fix it,
  then says how it went. Add `internet = { permission = "admin" }` to
  `[commands]` to use it.
- `status` says whether the internet is up.

## [1.9.0] - 2026-12-11

### Added
- In the console's Contacts tab, a contact checked in on team channels has
  a dot in each team's color after its name.
- Console conversations: a sender with contact details shows as "First Last
  (radio name)"; messages are under a line for their day; back-to-back
  messages from one sender share one name; and messages that name this node
  are edged in orange.
- The console's Channels tab adds channels: **New or join…** starts a
  private channel (with a new key) or joins one with the key you were given,
  or adds a hashtag channel. A channel's **Actions** show a private
  channel's key to copy, and remove it from the radio.
- `[[teams]]`: private channels for contingency teams, each with a color,
  joined at startup (added to the radio if they aren't there). The console
  won't remove them. Everything said on them is recorded in
  `data/team_<date-time>.txt` (a new file past 1 MB), and a restart fills
  their conversations in the console back in from the record, then adds
  what the radio kept meanwhile. They take check-ins too, each team's shown
  in its color on the map.
- A contact's first name, last name and a note, set from its Actions in the
  console and kept in `people.json`; the name shows beside the radio's.
- Click a check-in's pin on the map to send that radio a direct message,
  in a box over the pin, which then shows whether it was delivered.
- Click (or tap) a county on the map to zoom to it.
- Check-ins are kept for each radio on each channel, so a radio checked in
  with two teams has a pin for each, and `checkout` checks it out of the
  channel it's posted on. Pins at the same spot are stacked so each shows.
- Boxes on the Map tab show or hide check-ins by channel: All, the
  `[checkins]` channel, and each team.
- The map shows the repeaters the radio knows the position of, from their
  adverts, with a Repeaters box in Filters. One whose adverts don't say
  where it is isn't shown. Repeaters whose triangles would overlap share
  one with a count; clicking a triangle lists its repeaters.
- The installer links `meshup`, `meshdown`, `meshlog` and
  `mesh-contingency-console` into `~/.local/bin`, so they run by name from
  anywhere; an update does it too. It leaves anything else by those names
  alone, and says what to do if that folder isn't on your PATH.

### Fixed
- The bot's state files (check-ins, alerts posted, advert times) are on disk
  before they replace the last copy, so a power cut right after a change
  can't lose it.

## [1.8.0] - 2026-12-11

### Added
- `meshup`, `meshdown` and `meshlog`, next to `mesh-contingency-console` in
  `.venv/bin`: start the bot's service, stop it (which frees the radio for
  the MeshCore app), and watch its log.

### Changed
- The console's map shows a county's name when you point at the county (or
  tap it), in large letters at any zoom, and highlights the county. The
  names no longer overlap each other or the towns.

## [1.7.0] - 2026-12-11

### Added
- `forecast <zipcode | county, ST>`: the next 5 days from the NWS forecast,
  each day's high and the low that night, the sky, and the chance of rain
  when it's 20% or more, most days in one message. Public in
  `config.example.toml`; on an existing node, add
  `forecast = { permission = "public" }` to `[commands]`, since a command
  without a line there is disabled.
- `verse` is back, with the offline Bible: `verse john 3:16` or
  `verse ps 23:1-3` replies from the Berean Standard Bible that comes with
  the bot, and `verse` alone with the verse of the day. Public in
  `config.example.toml`; on an existing node, add
  `verse = { permission = "public" }` to `[commands]`.
- `shutdown confirm`: an admin stops the bot over the mesh. It stays stopped
  until it's started on its computer or the computer reboots; `shutdown`
  alone only says so. On an existing node, add
  `shutdown = { permission = "admin" }` to `[commands]` to turn it on.

## [1.6.0] - 2026-12-04

### Added
- Check-ins and a map in the console. Radios check in on the channel set
  in the new `[checkins] channel` (e.g. `"#contingency-comm"`): a post of a
  position (`32.35008, -99.77465`) checks the radio in, and a post of
  `checkout` checks it out; the node answers on the channel,
  `@[Dana] checked in` (at most every 5 minutes per radio). A new Map tab
  lists each radio's latest check-in and shows them on a map of the
  `[alerts] counties`: outlines, towns and highways, and streets and county
  roads as you zoom in, with drag and zoom. Check-ins are kept in
  `checkins.json` until the radio checks out or they're cleared, one at a
  time, from the console. Each check-in shows its nearest cross streets
  (`S 14th St & Sayles Blvd`), worked out from the map with no network. The
  map comes from the Census Bureau's TIGERweb once, is kept in
  `basemap.json`, and works offline. The log says who checked in, never
  where.
- Admin buttons in the console: a bar under the header with `Advert`,
  `Status` and `Test alert`, which run those commands on the node and show
  the reply on the page. `Advert` and `Test alert` ask for a second click,
  since they reach the whole mesh. A command `[commands]` doesn't turn on
  has no button.
- `Weather…` in the console's bar: type a zipcode or a county and state,
  and the `wx` reply shows on the page.
- A zero-hop advert button in the console's bar.
- The console's radio panel (`Radio…`): the radio's name, TX power,
  position, frequency settings (MeshCore's presets, or the four values),
  manual-add mode, clock, reboot and statistics; adding and removing
  channels; adding contacts it heard, or from a contact card; this node's
  card.
- Contact actions in the console: find, trace and reset a path; share a
  contact, show its card, remove it; log in to a repeater, room server or
  sensor for its status, telemetry, neighbours and access list, and as admin
  type commands to its command line.
- The radio panel also has: which kinds of node to add even in manual-add
  mode (and replacing the oldest when the list is full); who may ask the
  node for its battery, location and sensor telemetry; Nearby nodes, which
  asks the nodes in direct range to answer.
- Room servers in the console: the room's posts show with who wrote each,
  and you can post in it.

### Changed

- The console's tabs (Channels, Contacts, Map) are easier to read: plain
  labels, equal widths, and the unread count beside each label; the list
  on the left is a little wider.
- Requires mesh-commands 0.2.1 (in `packages/mesh-commands`).

### Fixed

- Once logged in to a room server, a post in the room such as `help` or
  `wx 79601` ran as a command, and the reply was posted in the room as the
  node; a post that wasn't a command got `unrecognized user or function`
  back in the room. The bot now answers only plain direct messages: not a
  room's posts or a repeater's command-line replies.

## [1.5.0] - 2026-12-03

### Added
- The console can message as the node: pick a channel, or a contact, and
  type. Each message you send shows how it went (`delivered` or `not
  delivered` to a contact, `sent` or `not sent` on a channel), and the
  counter shows how much fits in one message.
- The console lists the radio's contacts, most recently heard first, with
  their kind, when they were last heard and how many hops away they are,
  and a search by name or key. Only companion radios can be messaged.
- Console contacts can be sorted (recently heard, latest messages, name)
  and shown by kind or favorites only.
- The console has Channels and Contacts tabs, each with its unread count,
  and the look of meshcontingency.com.
- Console favorites: star a contact and it comes first in the list. The
  star is kept on the radio, in the contact's favorite flag.
- The node's replies in the console show whether they were delivered.

### Changed
- Someone you've messaged from the console is chatted with until the bot
  restarts: what they send back that isn't a command they may run gets no
  `unrecognized user or function` reply. Their commands still work.
- mesh-commands: `MeshLink.send` returns whether the message was delivered,
  and `Dispatcher` takes `chatting`, which says which senders are being
  chatted with.

## [1.4.1] - 2026-12-02

`wx` tells more: when alerts end, what it feels like, humidity, poor visibility
and the forecast, with alerts most severe first. (There was no 1.4.0.)

### Added
- `wx` tells more, in the same one message: when each alert ends
  (`Tornado Warning til 6:15PM`), what it feels like when the heat index or
  wind chill is 3F or more off, the humidity, the visibility when it's
  under 3 miles, and the forecast for the next two periods
  (`Today 76F Mostly Sunny | Tonight 58F Rain Showers`). The forecast is
  left out first when the message is full. No wind now reads `calm`. The
  bot's log of a `wx` also gives the visibility and the forecast's wind.

### Changed
- `wx` puts alerts most severe first. When their end times would push an
  alert out of the message, the end times are left out, so every alert's
  name is there.

## [1.3.0] - 2026-12-01

The console is back, as a read-only page of the radio's conversations.

### Added
- The console is back, as a simple read-only page of the radio's
  conversations: every channel on the radio, with the node's own posts, and
  the direct messages people send the node, with its replies.
  `mesh-contingency-console` opens it in a browser on the node's computer.
  Turn it on with `[console] enabled = true` (it's off by default). It
  listens on 127.0.0.1 only, behind a key made at each start (in
  `console.url`). Messages are kept in memory only, the newest 200 per
  conversation; nothing is written to disk or the log. It needs no extra
  packages.

### Changed
- `[console]` is no longer a removed section: `enabled` and `port` work
  again. Its old remote-console settings (`remote`, `remote_port`, `host`,
  `cert`, `key`) are ignored, with the warning for removed settings.

## [1.2.0] - 2026-11-30

The `wx` weather command is back, for anyone, and a `status` command for admins.

### Added
- The `wx` command is back: `wx <zipcode>`, `wx <county, ST>` or
  `wx <NWS county code>` replies with the current conditions, the chance of
  rain in the next 6 hours and any active alerts, in one message. The example
  config lets anyone use it (`wx = { permission = "public" }`); like any new
  command it starts disabled until `config.toml` lists it in `[commands]`.
  A config that already lists `wx` no longer gets the "no longer exist"
  warning.
- The `status` admin command: how the node is doing in a message or two —
  the bot's uptime, the radio (model, uptime, battery, contacts), the alert
  channel, the watched counties and when the NWS last answered, the last and
  next weekly test, and the last flood advert. Add
  `status = { permission = "admin" }` to `[commands]` to turn it on.

## [1.1.0] - 2026-11-23

An admin command to advert the node, and an advert when it starts.

### Added
- The `advert` admin command: `advert` makes the node send a flood advert
  now, so radios across the mesh can find it, and `advert zero` a zero-hop
  one. It counts towards `[advert] every_hours`, like an advert sent with
  SIGUSR1. Like any new command it starts disabled until `config.toml` has
  `advert = { permission = "admin" }` in `[commands]`.

### Changed
- The node adverts when it starts, by default (`[advert] at_startup` now
  defaults to true; set it to false to stop it). The advert is flood or
  zero-hop as `[advert] flood` says. It's skipped if one of the same kind
  went out in the last 30 minutes, so a bot that systemd keeps restarting
  doesn't flood the mesh every 30 seconds.

## [1.0.0] - 2026-11-23

Mesh Contingency is cut down to one job: National Weather Service alerts for
your counties, posted to MeshCore's Public channel, with `alert`,
`testalert` and `help` for its admins ([plan](docs/plans/simplify.md)).
Everything removed is kept on the tag `archive/full-system` (and the branch
`archive/full`); the phone app's APK and the desktop installers stay on the
v0.12.0 and earlier GitHub releases. A 0.x config still starts: what no
longer exists is ignored, with one warning naming it.

### Removed
- The web console and the remote console: `mesh-contingency-console`,
  `[console]`, and the `console` extra (aiohttp, cryptography).
- The phone app and the desktop app (`app/`), and CI's builds of them.
- Every command but `alert`, `testalert` and `help`:
  - users and joining: `join`, `approve`, `users`, `remove`, `whois`, ...
  - the mailbox: `msg`, `inbox`, `setpass`, `clearinbox`, sealing
  - email: `qm`, `setqm`, `email`, `emailall`, `setemail`
  - check-ins: `ok`, `status`, `checkins`, `roster`
  - weather on request: `wx`, `area`, `alertmap`
  - the rest: `comm`, `verse` and the Bible, `health`, `history`, `backup`,
    `radio`, `advert`, `contact`, `contacts`, `reload`
- `users.toml`, its reloading, and radio names synced into it.
- The node watch (`[watch]`: admins told about problems), backups
  (`[backup]`), new-contact notices and auto-adding by node type
  (`[contacts]`), and the email caps in `[limits]`.
- The `#contingency-wx` and `#contingency-comm` channels: the bot no longer
  adds or renames any channel.
- The installer's `--console`, `--alert-channel` and `--comm-channel`.
- `examples/mesh-dice`, `ENCRYPTION_NOTES.md`, `requirements.txt`, and
  pycryptodome as a dependency.
- The finished plans in `docs/plans` (on the archive branch); the roadmap is
  now short.

### Changed
- **Alerts go to the Public channel** by default, found by its key in
  whatever slot it's in. A radio without Public posts nothing: the bot
  warns at startup, `alert` and `testalert` say so, and `install.sh --check`
  stops on it. The default test message no longer names a channel.
- `[alerts] channel` picks another channel for the alerts, `alert`,
  `testalert` and the weekly test: `"Public"`, or a hashtag channel such as
  `"#wx-test"`, to try a node out without posting to everyone. A hashtag
  channel the radio doesn't have is added to its first empty slot. A
  `channel` left in `[commands.alert]` is ignored with a warning.
- **Admins are in `config.toml`:** `[admins] keys = ["<64-hex key>", ...]`.
  With no `[admins]`, the bot still reads `[admin] keys` from an old
  `users.toml`, with a warning to move them.
- On a radio in manual-add mode, the bot adds only the admins' radios when
  they advert, and never changes that setting itself.
- **The command machinery is its own library**, `mesh-commands` 0.1.0 in
  `packages/mesh-commands` (import name `mesh_commands`), with no imports
  from Mesh Contingency and its own README, CHANGELOG and tests, which CI
  runs on their own. `mesh_contingency.api`, `.registry`, `.limits`,
  `.running`, `.output`, `.testing` and the `help` command moved there;
  commands of your own import from `mesh_commands`. Installing takes both:
  `pip install -e packages/mesh-commands -e .`.
- **The installer** asks a new node for its counties
  (`Taylor, TX; Jones, TX`) and, optionally, its first admin's key, and
  writes them into `config.toml`; `--counties` and `--admin-key` answer
  without asking, and a skipped answer stays on the to-do list. It no
  longer makes `users.toml`, and an update asks nothing. Its version line
  names the release (`git describe --match 'v*'`).
- **`install.sh --check`** reads the config as the bot does. It stops on a
  config mistake or no counties before starting, and on no Public channel
  or an alert watcher that didn't start after; no admins is a note.
- `config.example.toml` and the README are cut down to what's left.

### Added
- A filter for the automatic alerts: `[alerts] severity` (Extreme, Severe,
  Moderate, Minor, Unknown) and `[alerts] events` (event names, any case).
  An alert is posted if it passes every filter set; with neither, all are.
  A filtered-out alert is remembered as seen, so changing the filter later
  doesn't post old alerts.
- The one-command install
  (`curl -fsSL https://raw.githubusercontent.com/DJSnitker/mesh-contingency/main/install.sh | bash`),
  with `--check`, and the USB port check: with a radio plugged in, it says
  what keeps you from opening it (the group to join, a login that hasn't
  picked up a new group yet). It runs without sudo and refuses root, and
  prints the one-time commands that need an admin's sudo. CI lints it with
  shellcheck and runs a fresh install and an update.

## [0.12.0] - 2026-11-11

The web console from other computers: console users log in over the local
network, over HTTPS, from any laptop, tablet or phone, as an operations
center needs (roadmap item 20, `docs/plans/remote-console.md`). Console
users are separate from radios: a console user needs no radio, and no radio
(even an admin's) logs in to the console. The console on the node's own
computer, and the app, work as before.

### Added
- **Console users:** a name and a password (12 characters or more), made
  on the node's computer with `mesh-contingency-console user add NAME`,
  and `user password|remove|list`. They work with the bot stopped, so
  they're the way back in. Kept in `console_users.json` next to
  `config.toml`: scrypt hashes only, readable only by the bot's account,
  left out of backups.
- **The remote console** (`remote = true` under `[console]`): the console
  on every address of the node's computer, port 8738 (`remote_port`), over
  HTTPS, answering only local-network addresses; an internet address is
  refused before the login page, even through a port forward. The bot makes
  its own certificate the first time (`console_tls/`, no internet needed)
  and prints its SHA-256 fingerprint at each start, to check against the
  browser's; or set `cert` and `key` to your own.
  `mesh-contingency-console cert show|renew`.
- **Logging in:** a **Log in** page; a login lasts until 30 minutes without
  being used (a page left open, refreshing itself, doesn't count), 12 hours
  at most, **Log out**, or a restart of the bot. A wrong name and a wrong
  password get the same answer; 5 failed logins for a name, or 10 from a
  device, within 15 minutes, wait 15 minutes (`user password` on the node
  lets that name in at once). Each login, failure, lockout and logout is in
  the journal, never a password.
- **The console's new pages:** **Console users** (add one, give one a new
  password, remove one after asking; not yourself), **Account** (who you
  are; **Change password**, the current one first), who's logged in at the
  foot of the menu with **Log out**, and the remote console's addresses and
  fingerprint on the Dashboard's **Remote** row.
- **What console users do is theirs:** `history` says `by sam (console)`, a
  message left from Mailbox comes from `sam (console)`, and rate limits and
  **Confirm** questions are each person's own. Adding, changing and
  removing console users is in `history` too. The console on the node's
  computer is still `console`.
- **The node watch tells the admins about failed console logins:**
  `failed_logins` under `[watch]` (default 10, within 15 minutes, from any
  devices; 0 turns it off): `Node problem: 12 failed console logins in 15
  min, from 192.168.1.50`, and `Node ok again` once it's quiet. Only with
  the remote console on.
- `ENCRYPTION_NOTES.md`: how private messages are, over MeshCore.

### Changed
- `radio` over the mesh now says `radio: changes only from the web console`
  (a console user on another computer can change the radio's settings too).
- The `[console]` extra needs `cryptography` (for the certificate).
- CI: the Linux desktop build gets `bsdtar` even when the runner can't
  resolve Ubuntu's mirrors (it asks public resolvers, then retries).

### Upgrading
- Install the extra again, for `cryptography`, and rebuild the console's
  app: `.venv/bin/pip install -e ".[console]"`, then
  `cd console && npm ci && npm run build`. Restart the bot.
- Nothing changes until you set `remote = true`; then make a console user
  first (`mesh-contingency-console user add NAME`), and open the port in
  the node's firewall to the local network if it has one. The wiki's Admin
  Guide, *Use the console from other computers*, has the steps.

## [0.11.0] - 2026-10-25

The app on a computer: a desktop app for Windows, Mac and Linux, with your
radio over Bluetooth or a USB cable (roadmap item 18,
`docs/plans/desktop-app.md`). Its installers are attached to this release
with the Android APK. The bot and the web console are unchanged.

### Added
- **The app can use a radio on a USB cable**, on a computer: the Node
  screen's **Connect over USB** (Web Serial, in Chromium: the desktop app to
  come, roadmap item 18, or Chrome and Edge). It remembers which way the
  radio was connected and reconnects to its port without asking. Phones
  stay Bluetooth only.
- **The desktop app** (Electron, in `app/electron/`): the app in a window on
  a computer, with its own lists to pick a radio over Bluetooth or a USB
  port, and a box for the radio's Bluetooth PIN. `npm run desktop` in
  `app/` runs it. The screens say "computer" there instead of "phone".
- **Desktop installers:** CI's Desktop build job makes them on each system,
  for each release to attach: a Windows installer, Mac disk images (Apple
  silicon and Intel), and a Linux AppImage, `.deb` and `.pacman` package,
  all unsigned (the Mac ones signed ad hoc). `npm run desktop:dist` in
  `app/` makes this system's. On the desktop, Open-source licenses lists
  Electron and Chromium in place of the Android libraries. Installing each
  one, and the first-run warnings: `app/README.md`, "Installers".

### Changed
- **The app shows the radio's name only once it's connected:** before
  that, "Your radio isn't connected" and "Connecting to your radio", not
  the name remembered from last time.

## [0.10.0] - 2026-10-25

The web console laid out like the phone app, and a log that no longer
keeps what anyone wrote. The phone app is unchanged (its APK is attached
again, as 0.10.0).

### Changed
- **The log no longer has what anyone wrote**: for every command, the bot
  prints only the sender, the command's name, whether it was refused, failed
  (the kind of error) or timed out, and how long each reply was. Never the
  command's text or the reply, which the journal kept for months: `qm`
  emails, `status` look-ups, `whoami`'s addresses. A message that isn't a
  command shows as `not a command`; a console post to a channel, as its
  channel and length. A `CommandResult`'s `console` is no longer printed.
  `qm`, `email` and `emailall` are now private commands. The README's
  "Privacy of the log" says how to clear what older versions logged.
- **The web console is laid out like the phone app** (roadmap item 17,
  `docs/plans/console-like-app.md`): its menu is the Dashboard; Mailbox,
  Check-ins, Contacts, Weather and Bible; then Radio, Users and History. In
  a window as narrow as a phone, the menu is the app's tab bar along the
  bottom, with More for the rest. **Mailbox** is the Inbox page and
  *Leave a message*. **Contacts** has two tabs: Channels, each opening as a
  chat thread with a box to post to it as this node
  (`POST /api/channels/{slot}/messages`, recorded in `history`), and an
  unread count on each, on the tab and beside Contacts in the menu; and the
  radio's contacts (moved from Radio: filter, Reset path, Remove). Radio is
  now Advertise, Backup and the radio's settings. The Send page is gone
  (`/inbox` and `/send` lead to Mailbox and Contacts). The console doesn't
  chat with people directly: they talk through `msg` and the channels, and
  a direct message to the node is always a command.
  New: **Bible** (the verse of the day, and looking one
  up), **Look up a check-in** on Check-ins, and on Weather, starred
  counties first (kept in the browser) with the rest under Show more, and
  **Weather anywhere** (`wx`). Every page shows a spinner
  while it reads. The phone app and the console share their rows, folding
  sections and spinners.

### Upgrading from 0.9.0

```sh
git pull
.venv/bin/python -m pip install -e ".[console]"   # or -e . without the console
cd console && npm ci && npm run build && cd ..     # if you use the console
```

Then restart the bot. Nothing in `config.toml` changes. The console's pages
moved: Chat and Radio's Contacts tab are now **Contacts**, and Inbox is
**Mailbox**; an old bookmark to `/inbox` or `/send` still leads there. Its
link changes at the restart, as always: run `mesh-contingency-console`.

To clear what older versions logged (commands' text and replies), see
"Privacy of the log" in the README; it needs `sudo` and can't be undone.

**The phone app:** `mesh-contingency-0.10.0-debug.apk` installs over 0.9.0
and keeps the app's data.

## [0.9.0] - 2026-10-25

The phone app (`app/`) for users, over their own radio's Bluetooth: an
Android debug APK is attached to the release. And `area`, a public command
for the counties the node watches.

### Added
- **`area [county, ST]`**, a public command: alone, the counties `[alerts]`
  watches; with one, that county's latest report (alerts, conditions, wind,
  how old it is, the next forecast period) in one message, from the reports
  the bot keeps every 15 minutes, so it never waits on the NWS. Those
  reports now run whenever `area` is on, not only with the web console. Add
  `area = { permission = "public" }` to `[commands]` to turn it on.
- **The phone app's Weather and Bible tabs:** a card for each county the
  node watches (`area`), with favorites kept on the phone, shown first and
  loaded by themselves, and the rest under Show more; the weather for any
  other place (`wx`). The verse of the day, asked for once a day, and any
  verse looked up (`verse`).

- **The phone app's frame** (`app/`, roadmap item 16): an Angular and
  Capacitor app for users, `com.meshcontingency`, with its screens laid out
  (each says what it will do), an Android project that builds a debug APK,
  and CI jobs for both. See `app/README.md`; `npm run android:run` there
  runs it on an Android emulator.
- **The phone app connects to the user's radio** over Bluetooth: the Node
  screen finds MeshCore radios, connects, shows the radio's name, battery
  and firmware, sets its clock from the phone's, and reconnects to it when
  the app opens. Android asks only for Nearby devices (location only on
  Android 11 and older), and release builds have no internet permission.
- **The phone app reaches the node:** pick the node from the radio's
  contacts (or send an advert so it hears you), see whether you're a user
  (`whoami`), and Join. Commands go one at a time, retried until delivered;
  numbered replies are put back together; the node's notices (new message,
  welcome) are shown. The replies the app reads are pinned in
  `tests/fixtures/app_replies.json`, which the bot's tests and the app's
  both check.
- **The phone app's Mailbox:** open your inbox (with your passphrase, if
  you set one, never kept), page through it, clear the messages read or
  all, leave a message for a user, and set a passphrase, confirming first
  when sealed messages would be lost. A reply of several long messages,
  each in numbered parts, is now put back together message by message.
- **The phone app's Check-ins:** check in with one press (I'm ok, need
  help, need medical, sheltering in place, evacuating, no power) or in your
  own words, confirming each before it's sent, and look up someone's last
  check-in or your own.
- **The phone app's Email and Weather and verse screens:** email your
  preset contact, your group or any address (confirmed first), see and
  change your addresses; get the weather and alerts for a zipcode or county,
  and a Bible verse or the verse of the day.
- **The phone app's Chat:** direct messages with the radio's contacts
  (delivered or not shown for each) and its channels, to read and post (a
  post held to what fits after the radio's name); unread counts, on the tab
  too; the history kept on the phone until cleared. The node's messages
  aren't kept: its commands stay on the Node screen. In three tabs: Chat,
  your chats with people, newest first; Channels, the radio's channels;
  and Contacts, every contact (with a Find box once there are many), to
  start a chat with. The radio's channels and contacts are read once per
  connection, the channels first, and shared with the Node and Radio
  screens; until they are, the chats wait behind a spinner rather than show
  people by their keys.
- **The phone app's Open-source licenses page**, linked from the Radio
  tab: every package in the app and the Android libraries, each with its
  license and copyright notice.
- **Spinners in the phone app** wherever it waits: connecting to the radio
  (in the header too), a command to the node being sent or answered,
  reading the radio's channels, contacts or settings, changing a setting,
  a Weather card loading, a chat message being sent.
- **The phone app's Radio tab:** your own radio over Bluetooth (never the
  node's): its name, frequency, TX power, position, clock, battery and
  firmware; adverts nearby or across the mesh; rename it, set its power,
  position and whether adverts share it, and its clock from the phone's;
  its frequency by MeshCore preset or by value, which asks first, says how
  to go back and restarts the radio; and its contacts, to reset the path to
  one or remove one.

### Fixed

- **`checkins` counts only users:** `ok` is public, so a stranger's check-in
  made the summary say e.g. `6/5 checked in`.
- **`wx` survives a slow hourly forecast:** a read timeout or bad answer
  from the NWS's hourly forecast now only leaves out the chance of rain, as
  any other failure there already did.
- **Stopping disconnects the radio** even when it doesn't answer the request
  to stop fetching messages.
- **A computer restart is told as one, even when shutting down took the
  radio first:** the radio's USB can go a moment before the bot is stopped,
  and the next start told admins `Node problem: the radio was disconnected
  for 5h 35m (reconnect_failed), and it restarted`. Now it's `Node
  restarted: the computer started 9m ago; the radio was lost 5h 25m before
  (reconnect_failed)`.
- **`[contacts] auto_add`** that isn't a list of types (e.g. `"chat"`) now
  stops the bot with a clear message instead of a confusing one or a crash.

### Changed
- **The phone app:** the Mesh Contingency logo as its icon; the tabs are
  Mailbox, Check-ins, Chat, Weather, Bible, Node and Radio; the passphrase
  box on Mailbox folds away until opened. The Weather and verse screen
  became the two tabs. Email opens from Mailbox, not Node. Every screen's
  panels are spaced alike, and a screen opened from a link at the foot of
  another starts at its top.
- **The phone app on a tablet:** the screens are a column down the middle
  (720 px at most), the tab bar too, and the Weather cards go two across
  (a lone favorite fills the row; Show more keeps its padding).
  On a narrow phone, the Radio tab's settings no longer run off the right
  edge.
- **The phone app's debug builds share one signing key** (in the repo), so
  each new build installs over the last and keeps the app's data.
- `comm` is `alert` on its own channel, sharing its code.
- The web console stores its state under aiohttp `AppKey`s, which silences
  aiohttp's warnings.

### Upgrading from 0.8.2

```sh
git pull
.venv/bin/python -m pip install -e ".[console]"   # or -e . without the console
cd console && npm ci && npm run build && cd ..     # if you use the console
```

The install registers the new `area` command. It's off until listed under
`[commands]` in `config.toml`, and needs `[alerts] counties`:

```toml
area = { permission = "public" }
```

Then restart the bot. The phone app needs nothing else from the node: it
sends the same commands a user's radio does.

**The phone app:** install `mesh-contingency-0.9.0-debug.apk` from the
release on an Android 7 or newer phone (see `app/README.md`, "Installing it
on a phone"). It's a debug build, signed with the key in the repo, so it
installs over any build since 2026-10-25 and keeps the app's data. A build
from before then has to be uninstalled once first.

## [0.8.2] - 2026-10-23

Admins can set a user's email addresses, over the radio or from the console.
Pull request #62.

### Added

- **Admins can set a user's email addresses:** `setemail <name or key> qm
  <address> group <address> <address>` sets their `qm` address and `emailall`
  group (either part alone; a part with no address clears it), and tells the
  user what changed. The console's Users page has an Edit emails button on
  each user that does the same.

### Upgrading from 0.8.1

```sh
git pull
```

Then add `setemail = { permission = "admin" }` under `[commands]` in
`config.toml` (without it the command is off, with a warning at startup),
rebuild the console (`npm ci && npm run build` in `console/`) and restart the
bot.

## [0.8.1] - 2026-10-23

`wx` looks up a county as well as a zipcode. Pull request #60.

### Changed

- **`wx` takes a county as well as a zipcode:** `wx Taylor, TX` (or
  `taylor county tx`, or its NWS code `wx TXC441`) gives the weather at the
  county's middle and the alerts issued for the county. `wx 79601` works as
  before.

### Upgrading from 0.8.0

```sh
git pull
```

Then restart the bot. Nothing in `config.toml` changes, and the console
needs no rebuild.

## [0.8.0] - 2026-10-23

The web console now manages the radio itself: its contacts, its channels and
what's said on them, and its settings (name, power, position, clock, reboot,
frequency), and it shows the weather for the watched counties. It opens with
one command. And the bot sets the radio's clock at each start. Pull requests
#53 to #58.

### Added

- **`mesh-contingency-console`** opens the web console in the browser, on
  the node's computer: no more copying the link out of `console.url`. It
  checks the bot answers the link first, and says why if not (console off,
  bot not running, an old link), then opens it. The "Open the console's
  link" page mentions it.
- **Area Weather**, a new page in the web console after the Dashboard: a
  card for each county in `[alerts] counties`, whether or not there's an
  alert, with the latest
  reading from the nearest NWS station (temperature, conditions, wind,
  humidity), the next three forecast periods with their chance of rain, and
  the alerts out for it (the alert watcher's, not another request). The bot
  asks the NWS every 15 min and keeps the last report: when the internet is
  down, a card shows how old it is and why. Each county's middle and nearest
  stations are looked up once and kept in `area_weather.json`. New in the
  API: `/api/weather`.
- **Alerts on the Dashboard:** a row above Watch names the weather alerts out
  now, each with its counties (*Wind Advisory (Taylor, Jones)*), in orange,
  or says *none*, or that they can't be checked; it links to Area Weather.
  `/api/overview` has them as `alerts`.
- **`contact remove|path <name or key>`** (admins): take a contact off the
  radio, which holds only so many, or reset the path to one whose messages
  stopped getting through. Removing asks first, and says if the contact is a
  user or an admin, since they can't be messaged until they advert again.
  Add `contact = { permission = "admin" }` under `[commands]` to turn it on.
- **Contacts on the Radio page** of the web console: the radio's contacts,
  how many of how many, each with its type, whether it's a user or an admin,
  its path (direct, hops, or none) and when it was last heard, a filter, and
  **Reset path** and **Remove** buttons (Remove asks to confirm). New in the
  API: `/api/contacts`.
- **Channels on the Radio page:** the radio's channel slots in use, each
  with its name, whether it's Public, a hashtag channel (anyone who adds the
  name can read it) or private, and what the bot posts there. Keys are never
  shown. New in the API: `/api/channels`. Contacts and channels share a
  panel, a tab each.
- **Channel messages in the web console:** a channel on the Radio page opens
  to what the radio heard on it since the bot started, newest first (who,
  when, the hops and the signal), and what this node posted there; read
  again every 10 s while open. With the console on, the bot keeps the last
  200 of each channel in memory only: nothing is written to disk, and a
  restart forgets them. It still takes no commands from channels. New in the
  API: `/api/channels/{slot}/messages`, and a count and the newest time for
  each slot in `/api/channels`.
- **More of the admin commands in the web console:** **Post alert test**
  (`testalert`, which asks first, as it goes out on the air) and **Look up
  counties again** (`alertmap`) on Area Weather, and **Reload users file**
  (`reload`) on Users.
- **`radio`**, an admin command (`radio = { permission = "admin" }` under
  `[commands]`): the radio's name, frequency, bandwidth, SF and CR with the
  MeshCore presets that match, TX power, position, clock and firmware. Over
  the mesh it only shows them; from the web console it changes them:
  `radio name`, `power`, `position`, `clock`, `reboot` (asks first) and
  `freq` (a preset or the four values; asks first and says how to go back).
  After a reboot or a new frequency the bot stops with an error, for the
  service to start it again. The console's Radio page has a **Settings** tab,
  first, with a form for each, and the frequency set apart: it waits for the
  node's name to be typed. New in the API: `/api/radio` (never the radio's
  Bluetooth PIN).
- **The radio's clock is set at startup** from the computer's when it's 5 s
  or more off (`Set the radio's clock from the computer's: it was 4h 2m
  behind.`): the radio keeps no time across a reboot or a power cut, and
  dates its messages and adverts by it.

### Changed

- **The node watch doesn't announce a reboot from the web console**
  (`radio reboot`, `radio freq`) as a problem; it's only logged.
- **The web console's menu:** the Dashboard first, set apart by a line, then
  the other pages A–Z.
- `scripts/demo_console.py`: the web console on made-up data, to try it
  without a node and to take the wiki's screenshots (`--screenshots DIR`).

### Upgrading from 0.7.0

```sh
git pull
.venv/bin/python -m pip install -e ".[console]"   # or -e . without the console
cd console && npm ci && npm run build && cd ..     # if you use the console
```

The install adds the `mesh-contingency-console` command. The two new admin
commands are off until listed under `[commands]` in `config.toml`:

```toml
contact = { permission = "admin" }
radio = { permission = "admin" }
```

Then restart the bot. Area Weather, the radio's contacts and channels, and
setting the radio's clock need nothing new; the console can change the
radio's settings only with `radio` turned on.

## [0.7.0] - 2026-10-23

The node can be run from a browser on its own computer: the web console
shows the node at a glance and does everything an admin does over the radio,
without a radio in hand or 133-character replies. And a restart of the
computer no longer reads as a problem with the radio. Pull requests #41,
#43, #45, #46, #48, #50 and #51.

### Added

- **Web console** (`[console]` in `config.toml`, off by default; needs
  `pip install -e ".[console]"` and, from a git checkout, `npm ci && npm run
  build` in `console/`): the bot serves a web app on `127.0.0.1:8737`, opened
  with the link it prints at each start and writes to `console.url`. Its
  pages:
  - **Dashboard:** users, join requests, check-ins and messages waiting, the
    node watch, backups, `health`, and the live log.
  - **Users:** every user and admin with Whois, Reset passphrase and Remove,
    and the join requests with Approve and Deny.
  - **Check-ins:** who has checked in and who hasn't, with Clear check-ins.
  - **Inbox:** who has messages waiting, from whom, read or sealed, never
    what they say.
  - **History:** admin actions, newest first, with a filter.
  - **Send:** post to `#contingency-wx` or `#contingency-comm`, or leave a
    message in a user's inbox.
  - **Radio:** Advert, Flood advert and Back up now.

  It runs the same commands as over the radio, as the admin `console`: the
  same checks, rate limits and confirmations (with a Confirm button), and
  history `by console`. It answers only this computer, needs the key from
  the link (then a cookie), refuses other hosts and origins, and sends a
  strict Content-Security-Policy. Its fonts are bundled, so it works without
  the internet, and the Python package ships the app built. See
  [Web console](README.md#web-console).
- **A JSON API** under the console, for scripts on the node's computer:
  `/api/overview`, `/api/users`, `/api/requests`, `/api/checkins`,
  `/api/inbox`, `/api/history`, `/api/commands`, `POST /api/run` (a command's
  whole reply, with `asks` and `ok`) and `/api/log` (server-sent events).
- **For command authors:** `CommandResult(asks=True)` marks a reply that
  only asks to confirm; `own = True` keeps a command acting on the sender's
  own records off the console; `sends = True` offers a user command that only
  leaves something for someone else (as `msg`).

### Changed

- **Node watch** no longer calls it a problem when the radio restarted because
  the computer did (USB power comes back with it): on Linux it says `Node
  restarted: the computer started 1m ago, and the radio with it` instead.
- **Auto alerts** wait up to 2 minutes for the network before the first check,
  so right after the computer starts, `health` doesn't show `last check
  failed` just because the network wasn't up yet.

### Upgrading from 0.6.0

Nothing changes unless you turn the web console on. To update:

```sh
git pull
.venv/bin/python -m pip install -e .
```

and restart the bot. To use the web console:

1. Install its extra, and build its app (needs Node.js 22.22+ or 24.15+;
   the bot itself doesn't):
   ```sh
   .venv/bin/python -m pip install -e ".[console]"
   cd console && npm ci && npm run build && cd ..
   ```
2. Add to `config.toml`:
   ```toml
   [console]
   enabled = true
   ```
3. Restart the bot, and open the link it prints (`Web console:
   http://127.0.0.1:8737/?key=...`), also in `console.url`, in a browser on
   that computer. Each restart makes a new link.

After later updates that change `console/`, run `npm ci && npm run build`
there again before restarting.

## [0.6.0] - 2026-10-22

The node now looks after itself: admins get a direct message when something
goes wrong with it (a low battery, the radio restarting or lost, email
failing...) and when it's over, and the bot's data is backed up every day.
Users who mistype a command are told the one they meant. Pull requests
#33, #34, #36 and #37.

### Added

- **Node watch** (`[watch]` in `config.toml`, on by default): every admin gets
  a direct message when a problem with the node starts and when it's over: a
  low battery, the radio restarting, messages not delivered, email failing,
  repeated command errors, or a users file that can't be reloaded. Each
  problem is announced at most once an hour. `health` shows `watch: no
  problems` or the current ones. When the bot stopped because it lost the
  radio, it says for how long once the radio is back (`Node problem: the
  radio was disconnected for 7m (reconnect_failed); back now`). "Ok again"
  needs evidence (an email sent, a message delivered, a backup made; 30
  minutes for command errors), so a restart of the bot doesn't end a problem
  by itself.
- **Backups** (`[backup]` in `config.toml`, on by default): once a day the
  bot copies its data (`config.toml`, `users.toml`, the JSON files and the
  users file's backups) into a new dated folder in `to` (default
  `~/MeshContingencyBackups`), keeping the newest 7, with permissions kept.
  Best on a separate disk; the bot notes at startup when it isn't. A failed
  backup is retried hourly and reported by the node watch.
- **`backup`** (admins): make a backup now.
- **Suggestions for mistyped commands:** a user or admin who sends
  `resetpassword` gets `unknown command resetpassword; did you mean
  resetpass? help lists yours`, naming only commands they may run (an old
  name like `quickim` gets `qm`). Strangers still get only `unrecognized
  user or function`.

### Changed

- The users-file notice to admins now reads `Node problem: users.toml not
  reloaded: ...`, and is followed by `Node ok again: users.toml reloaded`
  once the file is fixed (unless `[watch] enabled = false`).

### Upgrading from 0.5.0

1. Stop the bot, then update and reinstall, which registers the new
   command:
   ```sh
   git pull
   .venv/bin/python -m pip install -e .
   ```
2. **Turn on `backup`** under `[commands]` in `config.toml`, or the bot
   names it as disabled at startup:
   ```toml
   backup = { permission = "admin" }
   ```
3. Optionally, send the backups to another disk (a USB stick, a second
   drive), which survives this one failing; without it they go to
   `~/MeshContingencyBackups`:
   ```toml
   [backup]
   to = "/mnt/usb/MeshContingencyBackups"
   ```
   The node watch needs no setting; see `[watch]` in `config.example.toml`
   to change its thresholds.
4. Start the bot. The startup log shows `Backups: every 24 h to ...` and
   `Watching the node every 5 min: ...`; the first backup is made straight
   away.

## [0.5.0] - 2026-10-22

Admins can now reach everyone at once with news on a second public channel,
`#contingency-comm`, and see at a glance who has checked in and who hasn't.
When an email can't be sent, the sender is told why. Pull requests #29–#31.

### Added

- **`comm <message>`** (admins): posts to a second public hashtag channel,
  `#contingency-comm`, for news and updates everyone should see at once.
  The channel is added to the radio at startup, like the alert channel.
  Pull requests #29 and #30.
- **`checkins [page <n>]`** (admins): a roll call of every user with their
  last check-in, or `missing`, five to a page.

### Changed

- **Email failures say why.** When `qm`, `emailall` or `email` can't send,
  the reply gives the cause (`qm: not sent, no internet at the node; try
  again later`) instead of `qm: failed`; the full reason goes to the
  console, and `health` shows the last failure. The unsent message is no
  longer left in `~/dead.letter` by s-nail, and a failed email doesn't
  count toward the daily limits. Pull request #31.

### Upgrading from 0.4.0

1. Stop the bot, then update and reinstall, which registers the new
   commands:
   ```sh
   git pull
   .venv/bin/python -m pip install -e .
   ```
2. **Turn on the new commands** under `[commands]` in `config.toml`, or the
   bot names them as disabled at startup:
   ```toml
   checkins = { permission = "admin" }
   comm = { permission = "admin" }
   ```
3. Start the bot. The startup log shows
   `comm: #contingency-comm is channel slot 2.` (or whichever slot was
   free). Ask people to add the hashtag channel `#contingency-comm` in their
   app.

## [0.4.0] - 2026-10-21

Weather alerts no longer need an admin: the bot watches a list of counties
and posts each new National Weather Service alert to the alert channel by
itself, and tests the channel every week. `alert` becomes the admins' way to
post their own message there. Pull requests #26 and #27. Tested on one node
and radio, with the first weekly test posted on 2026-10-21.

### Added

- **Automatic weather alerts** (`[alerts]` in `config.toml`): the bot checks
  the National Weather Service for the listed `counties` (`"Taylor, TX"`)
  every `every_minutes` (default 10) and posts each new alert to the alert
  channel once, named by county, with no admin needed. Each county's NWS
  code is looked up once and kept, so each round is a single request for
  every county. Already-posted alerts are kept in `alerts.json` too, so a
  restart doesn't repost. Posts show in `history` as by "auto", and `health`
  shows when it last checked. Off unless counties are listed.
- **`alertmap [county, ST]`** (admins): look up the NWS codes of the watched
  counties again; replies with one list of county names.
- **Weekly alert test** (`[alert_test]` in `config.toml`): a test message on
  the alert channel at a set day and time each week (`weekly = "Wednesday
  17:00"`, in `timezone`, daylight saving included), followed by the watched
  counties, and **`testalert`** (admins) to post it on request. `health`
  shows the next one.

### Changed

- **`alert <message>`** posts an admin's own message to the alert channel,
  instead of a zipcode's NWS alerts (the automatic alerts do that now, and
  `wx <zipcode>` shows a zipcode's alerts to anyone).

### Removed

- `weather.fetch_alerts`, which only the old `alert` used. A plugin calling
  it can use `weather.county_alerts`, or `fetch_weather(zipcode)["alerts"]`.

### Upgrading from 0.3.0

1. Stop the bot, then update and reinstall, which registers the new
   commands:
   ```sh
   git pull
   .venv/bin/python -m pip install -e .
   ```
2. **Turn on the new commands** under `[commands]` in `config.toml`, or the
   bot names them as disabled at startup:
   ```toml
   alertmap = { permission = "admin" }
   testalert = { permission = "admin" }
   ```
3. **`alert` now takes a message.** `alert 79601` would post the text
   "79601" to the channel. Tell your admins; for a zipcode's alerts, use
   `wx 79601`.
4. Optionally, **watch counties** for automatic alerts, and **test the
   channel weekly** (see `config.example.toml`):
   ```toml
   [alerts]
   counties = ["Taylor, TX", "Jones, TX"]

   [alert_test]
   weekly = "Wednesday 17:00"
   timezone = "America/Chicago"
   ```
   The bot keeps what it has looked up and posted in `alerts.json` next to
   `config.toml`.

## [0.3.0] - 2026-10-21

The node becomes something a group can rely on in an emergency: people join
and are managed over the mesh, leave each other messages (sealed with a
passphrase if they like), check in, and get weather alerts, and the bot runs
as a service that looks after itself. Pull requests #1–#24.

Tested on one radio so far; field testing with more radios is still to come
(see `docs/plans/roadmap.md`), and anything it finds will go into a 0.3.x
release.

### Added

- **Users file.** Users and admins move from `config.toml` to their own
  `users.toml`, keyed by full public keys. The bot reloads it while running
  (every 5 seconds, on `reload`, or on SIGHUP), applies a change only once the
  file is complete and valid, and keeps the previous users if an edit is bad,
  telling the admins why.
- **Joining:** `join` (anyone) asks the admins to become a user; `approve`
  lists and approves requests, `deny` turns one down.
- **User management for admins:** `users`, `whois`, `remove`, `resetpass`.
  For users: `whoami` and `leave`. `remove`, `resetpass` and `leave` ask
  first and act only when sent again within 5 minutes. Nobody can be made an
  admin over the mesh.
- **Messages between users:** `msg <name> <message>`, read with `inbox` and
  cleared with `clearinbox`. Up to 20 wait per person, for 30 days, with a
  short "new message" notice.
- **Sealed messages:** after `setpass <passphrase>`, messages to that user
  are stored sealed (scrypt and X25519) and opened only with
  `inbox <passphrase>`; the bot keeps only the public half of the key.
- **Check-ins:** `ok [status]` and `status <name>` (anyone), `clearstatus`
  (admins).
- **Weather alerts:** `alert <zipcode>` posts the National Weather Service
  alerts for a zipcode to the `#contingency-wx` channel; `wx` shows alerts
  first.
- **Users' own email settings:** `setqm`, `addgroup`, `cleargroup`.
- **Node tools for admins:** `contacts` (the radio's contacts, with users and
  admins marked), `roster` (who has messaged the node since it started),
  `health` (radio, battery, users, messages, errors, emails and the users
  file in one report), `history` (what admins have done, kept across
  restarts), `reload`.
- **Adverts** from the console while the bot runs (`advert`, `advert flood`,
  `contacts`), and on a schedule (`[advert]` in `config.toml`).
- **Contacts:** new contacts are announced to the admins, and the admins are
  warned when an impostor shares a user's key prefix.
- **Limits** (`[limits]`): rate limits by sender level (`public_rate`,
  `user_rate`, `admin_rate`) and daily email caps per sender and for the whole
  node (`emails_per_day`, `emails_per_day_total`). Mailbox messages expire
  after 30 days (`keep_days` in `[commands.msg]`).
- **Running as a service:** a systemd user unit (`deploy/`), with
  step-by-step instructions in the wiki. The bot exits when the radio is lost
  so systemd restarts it, and stops cleanly on SIGTERM.
- **Backups:** the users file is saved to `backups/` before every change the
  bot makes; the newest 5 are kept.
- **Documentation:** a wiki with every command A–Z, a User Guide, an Admin
  Guide and the service guide; a logo and styled README.
- **CI** on GitHub Actions: tests on Python 3.11–3.14, lint, a package and
  plugin install check, and Dependabot.

### Changed

- **Names are the radios' names.** A user is always known by their radio's
  name, exactly as it's advertised (spaces and punctuation included). `join`
  uses it, and the bot updates `users.toml` when a radio's name changes. A
  name with spaces can be put in parentheses: `msg (Sam T-Deck) hi`. Radio
  names with no name, control characters, parentheses or profanity are
  refused at `join`.
- **`quickim` is now `qm`** (quick message), and `setquickim` is `setqm`.
- **Keys are full public keys** (64 hex characters) everywhere in the users
  file; the 12-character prefixes of 0.2.0 are refused.
- The README command table is grouped by who can run each command.

### Security

- Everything the bot prints has terminal control codes escaped, so mesh text
  can't clear or recolour the terminal, set its title or rewrite lines.
- Email addresses typed on the mesh must be plain `user@domain.tld`, starting
  with a letter or digit; subjects have control characters stripped.
- Warnings at startup and on every users-file reload if `config.toml`,
  `users.toml` or `~/.mailrc` can be read by other accounts.
- State files (`mailbox.json`, `status.json`, `requests.json`,
  `history.json`) are created readable only by the bot's account.
- `meshcore` is held to the tested range (`>=2.3.17,<2.4`), and CI's GitHub
  Actions are pinned to commit SHAs.

### Upgrading from 0.2.0

1. Stop the bot, then update and reinstall, which registers the new commands
   and installs `pycryptodome`:
   ```sh
   git pull
   .venv/bin/python -m pip install -e .
   ```
2. **Move `[admin]` and `[users.*]` out of `config.toml`** into a new
   `users.toml` next to it (see `users.example.toml`). The bot refuses to
   start while they are still in `config.toml`, and says so. Replace each
   12-character key prefix with the **full** public key (64 hex characters,
   shown in the MeshCore app). `name` can be left out: the bot fills in each
   radio's name.
3. **Rename `quickim` to `qm`**: in `[commands]` in `config.toml`, and for
   each user in `users.toml`. If you miss one, the bot warns at startup and
   keeps working: it uses an old `[commands]` line for `qm`, and converts
   users' `quickim` addresses itself, with a backup.
4. **Turn on the new commands** by copying the lines you want from the
   `[commands]` section of `config.example.toml`. A command with no line is
   off, and the bot names it at startup (`... has no [commands.<name>]
   section; disabled.`).
5. Make the settings files private, as the bot will remind you:
   ```sh
   chmod 600 config.toml users.toml ~/.mailrc
   ```
6. Optionally, run it as a service: see "Running as a systemd Service on
   Linux" in the wiki.

[1.10.1]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.10.1
[1.10.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.10.0
[1.9.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.9.0
[1.8.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.8.0
[1.7.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.7.0
[1.6.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.6.0
[1.5.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.5.0
[1.4.1]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.4.1
[1.3.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.3.0
[1.2.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.2.0
[1.1.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.1.0
[1.0.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v1.0.0
[0.12.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.12.0
[0.11.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.11.0
[0.10.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.10.0
[0.9.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.9.0
[0.8.2]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.8.2
[0.8.1]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.8.1
[0.8.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.8.0
[0.7.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.7.0
[0.6.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.6.0
[0.5.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.5.0
[0.4.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.4.0
[0.3.0]: https://github.com/DJSnitker/mesh-contingency/releases/tag/v0.3.0
