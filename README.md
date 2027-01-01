<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/branding/mesh-contingency-lockup.svg">
    <img src="docs/branding/mesh-contingency-lockup-dark.svg" alt="Mesh Contingency" width="560">
  </picture>
</p>

<p align="center">
  <strong>Weather alerts over MeshCore.</strong><br>
  National Weather Service alerts for your counties, posted to the mesh as they're issued.
</p>

<p align="center">
  <a href="https://github.com/DJSnitker/mesh-contingency/actions/workflows/ci.yml"><img src="https://github.com/DJSnitker/mesh-contingency/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-38BDF8?logo=python&logoColor=white" alt="Python 3.11+">
  <a href="https://github.com/meshcore-dev/MeshCore"><img src="https://img.shields.io/badge/radio-MeshCore-FF5F1F" alt="MeshCore"></a>
</p>

---


## What it does

A small bot for a [MeshCore](https://github.com/meshcore-dev/MeshCore)
companion radio on a Linux computer's USB port:
- Every 10 minutes it asks the National Weather Service about the counties
  you list.
- It posts each new alert to MeshCore's **Public channel** (or one you pick), once:
  ```
  Taylor, TX ALERT: Severe Thunderstorm Warning | until Tue 6:00PM | Taylor; Jones
  ```
- Its admins can post there themselves, and test it, by direct message from
  their own radios.
- It checks the node's internet every hour, and messages the admins if it's
  down; they can reset the connection from their radios.
- Anyone can direct-message it `wx` and a zipcode or county for the
  weather there now, `forecast` for the next 5 days, or `verse` for a
  Bible verse.
- On its own computer, `mesh-contingency-console` shows the radio's
  conversations and contacts in a browser, and messages them as the node,
  and a map of the counties with where radios last checked in from.

Earlier versions did much more: users, a mailbox, email, check-ins, a full
web console, and phone and desktop apps. All of it is kept on the git tag
`archive/full-system`; [CHANGELOG.md](CHANGELOG.md) lists what went.

## Install

On Linux, as the user the node will run as. **Not with sudo**: the node, its
files and its service belong to that user.

```sh
curl -fsSL https://raw.githubusercontent.com/DJSnitker/mesh-contingency/main/install.sh | bash
```

It asks two questions, then installs everything without you:
- **counties**, e.g. `Taylor, TX; Jones, TX`;
- **your radio's public key**, to be the first admin (64 hex digits; in the
  MeshCore app, share your contact to see it). Enter skips it.

What it sets up:
- the latest release in `~/mesh-contingency`, with the bot in a `.venv`;
- `config.toml`, with your answers;
- a systemd user service, so the bot starts at boot;
- links in `~/.local/bin` to its commands ([`meshup`](#start-and-stop) and
  the others), so they run by name.

It never runs sudo. When a one-time step needs the computer's admin, it
prints the command to run instead:

| When | Command it prints |
|---|---|
| git or Python 3.11+ is missing | e.g. `sudo apt-get install git python3 python3-venv` |
| You can't open the radio's USB port | `sudo usermod -aG dialout "$USER"`, then log out and back in |
| Users can't turn on lingering | `sudo loginctl enable-linger "$USER"` |

Options go after `bash -s --`:

| Option | What it does |
|---|---|
| `--counties "Taylor, TX; Jones, TX"` | Answers the counties question |
| `--admin-key KEY` | Answers the admin key question |
| `--dir DIR` | Installs somewhere else |
| `--ref main` | Follows `main` instead of the releases |
| `--no-service` | Skips the service |

## Check it

Plug in the radio, then:

```sh
~/mesh-contingency/install.sh --check
```

**Before starting, it stops on:**
- no radio, or a USB port you can't open;
- a mistake in `config.toml`;
- no counties.

It also notes when there are no admins.

**Then** it starts (or restarts) the service and waits for the bot to say
it's listening. It also stops if the radio has no alert channel, or if the
alert watcher didn't start, and it shows any `Warning:` the bot printed.

Then, from an admin's radio:
1. Advert, so the node learns your radio.
2. Send the node `help`.
3. Send `testalert`: the test message should arrive on the channel.

## Configure

Everything is in `config.toml`, read when the bot starts. Restart after a
change with `systemctl --user restart mesh-contingency`.
[`config.example.toml`](config.example.toml) has every setting.

```toml
[alerts]
counties = ["Taylor, TX", "Jones, TX"]
every_minutes = 10                  # at least 5
# channel = "#wx-test"              # instead of Public, e.g. to try it out
severity = ["Extreme", "Severe"]    # optional filter
# events = ["Tornado Warning", "Flash Flood Warning"]

[alert_test]
weekly = "Wednesday 17:00"          # or "Wed 5:00PM"; leave out for none
timezone = "America/Chicago"

[admins]
keys = ["<64-hex public key>"]

[advert]
every_hours = 12                    # so radios can find the node
# at_startup = false               # it also adverts when it starts
```

**Alerts.**
- Each county is a name and state; `Taylor County, TX` works too.
- An alert several counties share is posted once, named by the first county
  it covers.
- What has been posted is kept in `alerts.json`, so a restart doesn't repeat
  anything.

**The filter.**
- With no filter, every alert is posted.
- `severity` takes the NWS's levels: Extreme, Severe, Moderate, Minor, Unknown.
- `events` takes event names, in any case.
- An alert must pass every filter you set.
- An alert that's filtered out is still remembered, so changing the filter
  doesn't post old ones.

**The channel.**
- Everything goes to Public unless `channel` names a hashtag channel, such
  as `"#wx-test"` (the `#` is optional). Use one to try the node out
  without posting to everyone: join the same channel on your own radio.
- The bot finds the channel by its key, in whatever slot it's in. Public's
  key is the same on every radio; a hashtag channel's comes from its name.
- A hashtag channel the radio doesn't have is added to its first empty slot.
  Public is never added or changed.
- Anyone in range reads what's posted to Public, and anyone who knows a
  hashtag channel's name can join it.

**The weekly test** posts a test message, then the counties watched. If the
bot isn't running at that time, that week's test is skipped.

**Admins** are radios' full public keys in `[admins] keys`. The bot replies
only to radios in its radio's contacts; on a radio in manual-add mode, it
adds the admins' radios when they advert, and nobody else.

## Commands

The node answers direct messages: the admin commands from its admins, and
`wx`, `forecast` and `verse` from anyone. Anything else gets `unrecognized user or function`
(except from someone you're chatting with from the [console](#console)).

| Command | Who can run it (example config) | What it does |
|---|---|---|
| `advert [zero]` | admins | Send a flood advert now, so radios can find the node (`zero`: only to radios in direct range) |
| `alert <message>` | admins | Post a message to the alert channel (Public unless set) |
| `forecast <zipcode or county, ST>` | anyone | The next 5 days: highs, lows, the sky and the chance of rain |
| `help [command]` | admins | List the commands you can use, or show how to use one |
| `internet [reset]` | admins | Check the node's internet now (`reset`: take the connection down and back up) |
| `shutdown confirm` | admins | Stop the bot; only its computer can start it again |
| `status` | admins | How the node is doing: radio, battery, contacts, internet, alerts, last test and advert |
| `testalert` | admins | Post the test message to the alert channel now |
| `verse [book chapter:verse[-verse]]` | anyone | A Bible verse, or the verse of the day; works without the internet |
| `wx <zipcode or county, ST>` | anyone | Current weather, chance of rain and active alerts for a US zipcode or county |

`shutdown` alone says what it does; `shutdown confirm` stops the bot: no
alerts, replies or console until it's started on its computer
([`meshup`](#start-and-stop)) or the computer reboots. The
computer and the radio stay on. It isn't taken in the bot's first minute, so
one the radio received while the bot was down can't stop it again.

`internet` says whether the internet is up, and `internet reset` tries to
fix it; see [Internet](#internet).

`alert` posts the message as typed. It must fit in one channel message: 133
characters, less the node's name and `: `. Who may run each command is set
in `[commands]`, as `admin`, `public` or `disabled`, with an optional
`rate = "5/hour"`; `[limits]` sets the defaults per level
(`public_rate = "10/hour"`, `admin_rate = "none"`).

`wx` takes a zipcode (`wx 79601`), a county (`wx Taylor, TX`) or an NWS
county code (`wx TXC441`) and replies in one message:
1. alerts, most severe first, and when each ends;
2. the sky and rain: the conditions, rain in the last hour, the chance of
   rain in the next 6 hours;
3. the temperature (and what it feels like, when that's 3F or more off),
   wind, humidity, and visibility when it's under 3 miles;
4. the forecast for the next two periods, e.g. today and tonight.

```
79601 Clear, 0% precip 6h | 55F S14mph 94%RH | Today 76F Mostly Sunny | Tonight 58F Rain Showers
```

Alerts always come first. When it doesn't all fit in a message, the
forecast is left out first, then other parts whole; if the alerts still
don't fit, their end times go, so every alert's name is there. It looks a zipcode up at
api.zippopotam.us, and everything else at api.weather.gov, so it needs the
internet. Only radios in the node's contacts get a reply (see Admins above).

`forecast` takes the same places as `wx` and replies with the next 5 days
from the NWS forecast: each day's high, the low that night, the sky, and the
chance of rain that day or night when it's 20% or more:

```
79601 Fri 72/48 Sunny | Sat 75/50 Mostly Sunny | Sun 68/45 Showers & T-storms 60% | Mon 70/47 Partly Cloudy | Tue 73/52 Sunny
```

In the evening it starts with tonight's low (`Tonight --/48 Clear`). Most
days it's one message; a wordy forecast goes on in a second or third.

`verse` alone replies with the verse of the day, the same for everyone that
day, from a list of 237 well-known ones. `verse john 3:16` looks one up, by
a book's name or abbreviation (`jn 3:16`, `1 jn 4:8`, `jude 24`), and a range within a
chapter (`verse ps 23:1-3`) numbers each verse after the first. Long ones
come as numbered messages, at most 8:

```
(1/2) John 3:16 For God so loved the world that He gave His one and only Son, that everyone who believes in Him shall not perish but
(2/2) have eternal life.
```

The whole [Berean Standard Bible](https://berean.bible/), which is in the
public domain, comes with the bot, so it needs no internet. The few verses
it leaves out of its main text, such as Matthew 17:21, are reported as not
there. `python -m mesh_contingency.bible.build` downloads it again to pick
up corrections to the text.

```toml
[commands]
help = { permission = "admin" }
alert = { permission = "admin" }
testalert = { permission = "admin" }
advert = { permission = "admin" }
status = { permission = "admin" }
internet = { permission = "admin" }
wx = { permission = "public" }
forecast = { permission = "public" }
verse = { permission = "public" }
shutdown = { permission = "admin" }
```

## Internet

The weather alerts need the internet, so the bot checks it when it starts
and then every hour. If it's down for about a minute of tries, each admin
gets a direct message, once per outage, and another when a later check finds
it back:

```
internet: down (no connection). No NWS alerts until it's back. To try to fix it: internet reset
```

```toml
[internet]
every_hours = 1        # 0 for never
# device = "wlan0"     # what to reset; worked out if left out
```

- A check opens a connection to public DNS servers (Cloudflare, Google and
  Quad9; any will do) and looks up a name. It sends them nothing.
- `internet` checks now, and so does `status`.
- `internet reset` takes the node's network connection down and brings it
  back up, then messages you whether the internet works. It can take a few
  minutes, and drops anything else using the connection, such as SSH. The
  radio is on USB, so the mesh isn't affected. It can't restart your router
  or fix your provider's outage.
- The reset needs NetworkManager (`nmcli`), which most desktop Linux systems
  and Raspberry Pi OS have. Elsewhere only the checks work.

**With nobody logged in** at the node, NetworkManager refuses the bot, which
warns at startup that `internet reset won't work`. To allow it, once, as the
user the bot runs as:

```sh
sudo tee /etc/polkit-1/rules.d/50-mesh-contingency.rules >/dev/null <<EOF
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.NetworkManager.network-control" && subject.user == "$USER") {
        return polkit.Result.YES;
    }
});
EOF
systemctl --user restart mesh-contingency
```

## Console

A page, in a browser on the node's own computer, of the radio's
conversations: every channel on the radio (Public and any others), with the
node's own posts, the direct messages people send the node with its
replies, and the radio's contacts. You can message a channel or a contact
from it, as the node. Turn it on in `config.toml`, then restart:

```toml
[console]
enabled = true
port = 8737    # on 127.0.0.1 only
```

Then run `mesh-contingency-console`. It checks the bot answers and opens the
page in your browser; `--print` shows the link instead. The page refreshes
every few seconds and marks conversations with new messages.

- **Only this computer.** The bot listens on 127.0.0.1 only. Each start makes
  a new key; the link with it is in `console.url` next to `config.toml`
  (readable only by you), so other accounts on the computer can't read it.
  After a restart, run `mesh-contingency-console` again.
- **Nothing is saved.** The newest 200 messages of each conversation are
  kept in memory from when the bot starts; a restart forgets them. They're
  never written to disk or the log.
- **Messaging.** Pick a channel, or a contact under Contacts, and type. A
  message goes out from the node, as one message: on a channel as
  `<node name>: <text>`, so a little shorter than to a contact (the counter
  shows how much is left). Each of yours shows how it went: `delivered` or
  `not delivered` to a contact (it's retried until the radio hears an ack),
  `sent` or `not sent` on a channel (the mesh doesn't ack those). Companion
  radios and room servers (once you've logged in to one) can be messaged;
  repeaters and sensors are listed but greyed out.
- **Chat.** Once you've messaged someone from the console, what they send
  back that isn't a command they may run is chat: it shows in the console,
  and the node doesn't answer it with `unrecognized user or function`.
  Commands they may run, like `wx`, still answer. Until the bot restarts.
- **Three tabs**: Channels and Contacts (your direct messages, then every
  contact on the radio), like the MeshCore app, and Map. A tab shows how
  many unread messages, or new check-ins, it has.
- **Contacts** show their kind, when their last advert was heard and how
  many hops away they are. Search them by name or key, show only one kind
  (or only favorites), and sort them by when they were last heard, by your
  latest messages with them, or by name. The page remembers your choice in
  that browser.
- **Favorites** come first in the list. Pick a contact (any kind) and press
  `☆ Favorite`. The mark is kept on the radio, in the contact's favorite
  flag, not in the browser, so it lasts through restarts.
- **Admin buttons**, in a bar under the header: `Advert` (a flood advert),
  `Status` and `Test alert` run those commands on the node, as an admin's
  direct message would, and show the reply below the bar. `Advert` and
  `Test alert` reach the whole mesh, so they ask for a second click. Only the
  commands `[commands]` turns on have a button; admin rights and rate
  limits don't apply, since the console is the node's own computer. The log
  says which command ran, never its reply.
- **Weather…** in the same bar opens a box for a zipcode or a county and
  state, and runs `wx` for it, as a message to the node would. The reply
  shows below the bar; nothing goes over the mesh. The log doesn't say
  which place.
- **Zero-hop advert** next to `Advert`: heard only by radios in direct range.
- **Radio…** opens the radio panel, to run the radio from the console
  instead of the MeshCore app:
  - its name, TX power, position (and whether adverts carry it), manual-add
    mode and which kinds of node it still adds by itself (on firmware that
    has it), who may ask it for its battery, location and sensor telemetry,
    its clock, a reboot, and its statistics;
  - **Nearby nodes**: asks the nodes in direct range to answer, with how
    well each hears this node and how well it's heard;
  - its frequency settings, from MeshCore's presets or the four values. It
    asks first: a node on other settings than the mesh hears no one. The
    radio reboots to use them, and the bot restarts with it;
  - its channels: add a hashtag channel, or a private one (with a key you
    paste, or a new one it shows you); remove one, except Public and the
    alert channel;
  - contacts the radio heard but didn't add (in manual-add mode), to add;
    adding one from a contact card (`meshcore://...`); this node's own card.
- **Actions** in a contact's header: find a path to it, trace it, reset it;
  share it with radios in range, show its card, or remove it from the radio.
  For a repeater, room server or sensor: log in (the password goes to the
  radio, never the log), then its status, telemetry, neighbours and, as
  admin, its access list and its command line (type `get tx`, `set af 2`
  and so on; the reply shows on the page, and the log never has the command);
  log out. A companion's telemetry, if it shares it.
- **Room servers**: log in from Actions, and the room's posts show in its
  conversation, each with who wrote it; type to post in the room.
- **Map and check-ins.** Radios check in on one channel, set in
  `[checkins] channel` (below). A radio checks in by posting its position
  there, `32.35008, -99.77465` (many radios can send theirs with a button),
  and out by posting `checkout`; the node answers on the channel,
  `@[Dana] checked in` (a radio's check-ins at most every 5 minutes) or
  `@[Dana] checked out`. A position anywhere else, a direct message or
  another channel, isn't a check-in. The Map tab lists each radio's latest check-in on each channel, newest first, and shows
  them on a map of the counties in `[alerts] counties`: their outlines,
  towns, and highways, and their streets and county roads as you zoom in.
  Each check-in also says where it is in words, from the map's named roads:
  `S 14th St & Sayles Blvd`, `Co Rd 150, 0.6 mi N of FM 89`, or
  `0.4 mi W of US Hwy 83 & FM 707` when it's off the road. That's worked out
  on the node's computer, so it needs no network, and is never logged. Pick
  one to find it on the map; drag to move, scroll or pinch to zoom, and
  click (or tap) a county to zoom to it; Fit shows them all again.
  Check-ins are kept in `checkins.json` across restarts until the radio
  checks out there or you clear it. A radio checked in on two channels (two
  teams, say) has two pins; pins at the same spot are stacked so each one
  shows, joined to the spot by a line. Boxes above the list choose what the
  map and the list show: All, the `[checkins]` channel's check-ins, and each
  team's, and Repeaters; the browser remembers the choice. The map also shows
  the repeaters the radio knows the position of, from their own adverts, as
  small blue triangles under the pins. Repeaters close enough that their
  triangles would overlap share one triangle with a count. Click a triangle
  for a list of its repeaters (just the one, for a lone triangle), with when
  each was last heard; click it again, or elsewhere, to close it. Pick one
  from the list to zoom in until it stands on its own (repeaters on the same
  tower never do, so the map stops at street level), and its list opens
  again there. A repeater whose adverts don't say where it
  is isn't shown; nothing is looked up anywhere else. The log says who checked in, never where.

  ```toml
  [checkins]
  channel = "#contingency-comm"  # a hashtag channel (added to the radio if it isn't there), or "Public"
  ```

  Without it there are no check-ins, though the map is still shown.
- **Channels.** The Channels tab's **New or join…** adds a channel to the
  radio: a hashtag channel by its name, or a private one, which only radios
  with its key hear. Leave the key empty to start one (the radio gets a new
  key), or paste the key you were given to join. A channel's **Actions** say
  what kind it is, show a private channel's key to copy and pass on, and
  remove it from the radio (not Public, the alert channel or a team
  channel).
- **Team channels.** Private channels for contingency teams to coordinate
  relief, one `[[teams]]` each, with its color on the map; the bot joins
  each at startup, adding it to a free slot if it isn't on the radio. The
  log never has their keys.

  ```toml
  [[teams]]
  channel = "team-comm"
  key = "<32 hex digits>"  # from the channel's Actions in the console, or whoever started it
  color = "green"          # green, yellow, blue, red, purple, pink, cyan, white, lime, teal, or "#rrggbb"

  [[teams]]
  channel = "team-comm-2"
  key = "<32 hex digits>"
  color = "yellow"
  ```

  Everything said on them is recorded, so a restart loses none of it: each
  message heard and each one the node posts, one line per message with when,
  from, to (the channel), sent or failed, the sender's clock, hops, SNR and
  the message, tab-separated, in `data/team_<date-time>.txt` next to
  config.toml (readable only by you), every team channel in the same files.
  Each line is on disk before anything else is done with it, and a new file
  is started before one passes 1 MB. After a restart each channel's
  conversation in the console is filled back in from the record, and the
  messages the radio kept while the bot was down come in after it and are
  recorded too.
  Team channels take check-ins too, the same way as the `[checkins]`
  channel: a post of a position checks a radio in, `checkout` checks it
  out, and the node answers there (and records its answer). A team's
  check-ins are in its color on the map and in the list, and so is its
  name in the Channels tab.
- **Who's who.** A contact's **Actions** have its first name, last name and
  a note (free text: a role, a phone number, where they're stationed), kept
  on this computer in `people.json` (readable only by you), never sent
  anywhere. The name shows beside the radio's in Contacts, the chat, the
  check-ins and the map; the note shows when you point at the chat's
  details, and Contacts' search finds names and notes. In Contacts (and
  its messages), a contact checked in on team channels has a dot in each
  team's color after its name, in the order of `[[teams]]`; point at it for
  which teams and when. In a conversation, a message from someone with
  details shows as "First Last (radio name)" (on a channel, when just one
  contact goes by that radio name).
- **Easier to read conversations.** Messages are under a line for their day
  (Today, Yesterday, then the date); back-to-back messages from one sender
  within 5 minutes share one name; and a message that names this node
  (`@[name]` or just the name) is edged in orange.
- **Message someone from the map.** Click a check-in's pin and a box opens
  over it: type a direct message (up to the usual length) and Send, or
  Close (Esc). It stays open to show how the message went (sent,
  delivered, not delivered); the conversation is under Contacts too. A
  radio that isn't a contact on the radio can't be messaged, and the box
  says so.
- **The map works offline.** It's made once, from the Census Bureau's
  TIGERweb, the first time the bot starts with a network, and kept in
  `basemap.json` (a few MB; about a minute to make for 20 counties); it's
  made again only when the counties change. Nothing is
  fetched while you look at it.
- Not in the console, on purpose: a factory reset, and exporting or
  importing the radio's private key.
- **The log** says where each message went and how many characters it had,
  never what it said, and which contacts were made favorites.
- The radio only hands over channel messages for the channels in its slots.

## Update

Run the install command again. It moves to the newest release, reinstalls,
and restarts the service if it's running. It never asks questions and never
touches your `config.toml` or saved data. A config from before 1.0 still
starts:
- settings that no longer exist are ignored, with a warning listing them;
- admins in an old `users.toml` are still read, with a warning to move them
  to `[admins]`.

## Troubleshoot

Everything the bot does is in its log, which shows names and command names
but never anyone's text:

```sh
journalctl --user -u mesh-contingency -f
```

| You see | What to do |
|---|---|
| `No serial device found` | Plug in the radio. The service tries again every 30 s. |
| `The radio isn't answering yet; waiting ...` | Normal if the radio has just been plugged in or restarted. If it goes on to `Could not connect`, check nothing else is using the radio, then replug it; the service tries again every 30 s. |
| `Lost the radio (...)` | The USB link dropped. The service reconnects once it's back. |
| `No Public channel on the radio` | Add MeshCore's Public channel back in the radio's app. |
| `no free channel slot on the radio for #...` | Delete a channel you don't use in the radio's app. |
| An admin gets `unrecognized user or function` | Check the key in `[admins]` is that radio's full key, then advert from it. |
| `couldn't check for alerts (...)` | No internet, or api.weather.gov is down. It tries again each round. |
| `internet reset won't work: ...` | See [Internet](#internet): NetworkManager is missing, or needs to allow the bot. |
| `N new alert(s) not posted (filtered out ...)` | That's the filter in `[alerts]` at work. |

To make the node advert now: send it `advert` from an admin radio, or run
`systemctl --user kill --kill-whom=main -s USR1 mesh-contingency` on its
computer.

### Start and stop

Only one program can have the radio's USB port, so to use the node's radio
with the MeshCore app, stop the bot first:

| Command | What it does |
|---|---|
| `meshup` | Start the bot's service. Disconnect the MeshCore app from the radio first |
| `meshdown` | Stop it, until `meshup` or a reboot. No alerts are posted meanwhile |
| `meshlog` | Watch its log: `Listening for direct messages` means it's ready |

The installer links them, and `mesh-contingency-console`, into
`~/.local/bin` so they run by name from anywhere (it says what to do if
that folder isn't on your PATH). They're in the node folder's `.venv/bin`.

To run it by hand instead of as a service, stop the service first:
`.venv/bin/mesh-contingency` finds the radio by itself; `-p /dev/ttyUSB0`,
`-c path/to/config.toml` and `--debug` are there if you need them.

## Uninstall

```sh
systemctl --user disable --now mesh-contingency
rm ~/.config/systemd/user/mesh-contingency.service
rm -f ~/.local/bin/mesh{up,down,log,-contingency-console}
systemctl --user daemon-reload
rm -rf ~/mesh-contingency          # keep a copy of config.toml and data/ (the team record) first if you want them
```

The radio keeps its own settings. If an older version put it in manual-add
mode, turn that off in the MeshCore app.

## Development

```sh
python3 -m venv .venv
.venv/bin/pip install -e packages/mesh-commands -e ".[dev]"
.venv/bin/python -m unittest                                        # the bot
(cd packages/mesh-commands && ../../.venv/bin/python -m unittest)   # the library
.venv/bin/ruff check .
```

The tests need no radio and no network.
[CI](.github/workflows/ci.yml) runs them on Python 3.11 to 3.14, along with:
- the library on its own;
- lint;
- a wheel install;
- the install script.

The commands run on [`mesh-commands`](packages/mesh-commands/README.md), a
library in this repo with no imports from Mesh Contingency. A command of
your own is written against it, then named in `config.toml` with
`handler = "module:attr"` or registered under the `mesh_contingency.commands`
entry point group. Its state is in `ctx.extras["state"]`.

**Security:**
- Keep `config.toml` writable only by you (`chmod 600`): whoever can change
  it chooses the admins. The bot warns if it isn't.
- Admins are matched by full public key. Two contacts sharing an admin's key
  prefix get no rights.
- Never put real keys in code, tests or issues.

## License

Proprietary. © 2026 Doug Snitker, all rights reserved; see [LICENSE](LICENSE).
