"""Post National Weather Service alerts to a MeshCore channel (Public unless
[alerts] channel names another), and
answer the admins' direct-message commands, through a companion radio on USB.

Commands come only by direct message. With [console] enabled, the bot also
keeps the radio's conversations in memory and serves them to a browser on
this computer (mesh-contingency-console), which can message the radio's
channels and contacts.
"""

import argparse
import asyncio
import contextlib
import glob
import os
import signal
import sys
import time
from pathlib import Path

from mesh_commands import DISABLED, LEVELS, CommandError, Dispatcher, KeyRoles, MeshLink, describe_rate
from mesh_commands.limits import wait_text
from mesh_commands.output import SafeOutput
from meshcore import EventType, MeshCore, SerialConnection

from .actions import ConsoleActions
from .alerts import (
    AlertTest,
    AlertWatcher,
    NoChannel,
    RadioSilent,
    channel_slot,
    load_alert_test,
    load_alerts,
    post,
    read_channels,
)
from .basemap import Basemap
from .chat import ConsoleChat
from .checkins import CHECKINS_FILE, CheckinChannel, Checkins, load_checkins
from .config import channel_settings, load_admins, load_commands, load_config, retired_settings
from .console import (
    ADVERTS_FILE,
    advert_at_startup,
    advert_on_schedule,
    load_advert,
    run_console_command,
    seconds_until_advert,
    send_advert,
    watch_console,
)
from .contacts import add_admins
from .conversations import ROOM_POST, Conversations, split_sender
from .internet import InternetWatcher, load_internet
from .people import PEOPLE_FILE, People
from .radio_control import RadioControl
from .state import State, duration
from .team import DATA_DIR as TEAM_DATA_DIR
from .team import TeamLog, load_teams, record_team
from .web import load_console
from .web.server import ConsoleServer

# config.toml in the project folder (the parent of this package).
DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"
# How long to wait for the radio when shutting down.
DISCONNECT_SECONDS = 5
# How long to wait for the radio to answer a question at startup.
RADIO_SECONDS = 5
# How long to give a radio that may still be starting to answer.
ANSWER_SECONDS = 15
# The ports Linux gives USB-to-serial adapter chips.
ADAPTER_PORTS = "/dev/ttyUSB"
# The radio's clock this far off the computer's (seconds) is set at startup.
CLOCK_SLACK = 5

def find_serial_port():
    """Return the first likely USB serial port, or None."""
    candidates = sorted(glob.glob("/dev/serial/by-id/*")) + sorted(
        glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*")
    )
    return candidates[0] if candidates else None


async def ask_radio(request, wanted, seconds=RADIO_SECONDS):
    """The payload of the radio's answer to request() if it is of type
    wanted, or None if it answered otherwise or not in time."""
    try:
        res = await asyncio.wait_for(request(), seconds)
    except Exception:
        return None
    return res.payload if res is not None and res.type == wanted else None


def warn_if_shared(path):
    """Warn if the config can be changed (or read) by other accounts: whoever
    can change it chooses the admins."""
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        return
    if mode & 0o077:
        print(f"Warning: {path} can be read or changed by other accounts (mode {mode:o}); "
              f"fix with: chmod 600 {path}", flush=True)


class AdapterConnection(SerialConnection):
    """A radio behind a USB-to-serial adapter chip, such as a CP2102. There the
    DTR line is wired to an ESP32 board's PRG button: left on, as it usually
    is, it's a button held down, and a radio that starts like that answers
    once and then no more. Turning it off after RTS, as here, doesn't restart
    the radio; before RTS, as SerialConnection(dtr=False) does, restarts it."""

    async def connect(self, *args, **kwargs):
        port = await super().connect(*args, **kwargs)
        self.transport.serial.dtr = False
        return port


def open_radio(port, baud, restart=False, debug=False):
    """A MeshCore for the radio on a serial port, not connected yet. With
    restart, connecting restarts the radio, if its board is wired for it. Both
    lines are always set: their defaults differ between meshcore versions, and
    RTS left on with DTR off holds the radio in reset."""
    if restart:
        connection = SerialConnection(port, baud, cx_dly=0.1, rts=False, dtr=False)
    elif os.path.realpath(port).startswith(ADAPTER_PORTS):
        connection = AdapterConnection(port, baud, cx_dly=0.1, rts=False, dtr=True)
    else:  # a board's own USB may send nothing with DTR off
        connection = SerialConnection(port, baud, cx_dly=0.1, rts=False, dtr=True)
    return MeshCore(connection, debug=debug, auto_reconnect=True)


async def wait_until_ready(mc, answered):
    """Keep asking a radio whose port is open until it answers, and still does
    once its contacts are loaded; False if it doesn't in ANSWER_SECONDS.
    answered is whether it has already."""
    loop = asyncio.get_running_loop()
    until = loop.time() + ANSWER_SECONDS
    waiting = False
    while True:
        if answered:
            await mc.ensure_contacts()
            if await ask_radio(mc.commands.get_time, EventType.CURRENT_TIME) is not None:
                await mc.ensure_contacts()  # asks again only if there were none
                return True
        if loop.time() >= until:
            return False
        if not waiting:
            waiting = True
            print(f"The radio isn't answering yet; waiting up to {ANSWER_SECONDS}s for it to start.", flush=True)
        await asyncio.sleep(0.2)
        answered = await ask_radio(lambda: mc.commands.send_appstart(timeout=2), EventType.SELF_INFO) is not None


async def connect(port, baud, debug=False):
    """Connect to the radio and load its contacts, or exit if it doesn't
    answer. A radio takes some seconds to start, and opening its port again
    could restart it, so open it once and wait; only then try restarting it.
    (MeshCore.create_serial waits 2 seconds before it does.)"""
    for restart in (False, True):
        if restart:
            print("Still no answer; trying to restart the radio.", flush=True)
        mc = open_radio(port, baud, restart, debug)
        if await wait_until_ready(mc, await mc.connect() is not None):
            return mc
        with contextlib.suppress(Exception):
            await asyncio.wait_for(mc.disconnect(), DISCONNECT_SECONDS)
    raise SystemExit(f"Could not connect to MeshCore device on {port}: it isn't answering.")


async def set_clock(mc):
    """Set the radio's clock from the computer's if it's off: the radio
    keeps no time across a reboot or a power cut, and dates its messages and
    adverts by it."""
    now = time.time()
    found = await ask_radio(mc.commands.get_time, EventType.CURRENT_TIME) or {}
    off = found["time"] - now if found.get("time") else None
    if off is not None and abs(off) < CLOCK_SLACK:
        return
    if await ask_radio(lambda: mc.commands.set_time(int(time.time())), EventType.OK) is None:
        print("Warning: couldn't set the radio's clock.", flush=True)
    elif off is None:
        print("Set the radio's clock from the computer's.", flush=True)
    else:
        print(f"Set the radio's clock from the computer's: it was {duration(abs(off))} "
              f"{'ahead' if off > 0 else 'behind'}.", flush=True)


async def main():
    # Everything printed may include text from the mesh; escape any terminal
    # control sequences in it.
    output = SafeOutput(sys.stdout)
    with contextlib.redirect_stdout(output):
        try:
            return await _main()
        except RadioSilent:  # with an error, so the service manager starts the bot again
            raise SystemExit("The radio stopped answering while starting; stopping.") from None


async def _main():
    parser = argparse.ArgumentParser(prog="mesh-contingency", description=__doc__)
    parser.add_argument("-p", "--port", help="serial port (auto-detected if omitted)")
    parser.add_argument("-b", "--baud", type=int, default=115200)
    parser.add_argument("--debug", action="store_true", help="verbose library logging")
    parser.add_argument("-c", "--config", type=Path, default=DEFAULT_CONFIG,
                        help=f"config file (default: {DEFAULT_CONFIG})")
    args = parser.parse_args()

    # Check the whole config before connecting, so mistakes show up straight away.
    config = load_config(args.config)
    admins, admin_warnings = load_admins(config, args.config)
    advert_on_start, advert_every_hours, advert_flood = load_advert(config)
    alert_settings = load_alerts(config)
    test_settings = load_alert_test(config)
    internet_settings = load_internet(config)
    registry = load_commands(config)
    console_settings = load_console(config)
    checkin_setting = load_checkins(config)
    teams = load_teams(config)
    for warning in [retired_settings(config), channel_settings(config), *admin_warnings]:
        if warning:
            print(f"Warning: {warning}")

    port = args.port or find_serial_port()
    if not port:
        raise SystemExit("No serial device found. Plug in the radio or pass --port.")

    print(f"Connecting to {port} @ {args.baud}...")
    # Its contacts are loaded, so direct messages can show the sender's name
    # and be replied to; keep them current as the radio learns new nodes.
    mc = await connect(port, args.baud, args.debug)
    mc.auto_update_contacts = True
    print(f"Connected to {mc.self_info.get('name')}. {len(mc.contacts)} contacts.")
    await set_clock(mc)
    if note := await add_admins(mc, admins):
        print(note)

    roles = KeyRoles(admins=admins)
    link = MeshLink(mc, roles)  # sends direct messages, one at a time, and says who sent each one

    # The state files (the alerts posted, the advert times), next to config.toml.
    state = State(args.config.resolve().parent)
    conversations = None
    send, send_later = link.send, link.send_later
    if console_settings.enabled:
        conversations = state.conversations = Conversations(node_name=mc.self_info.get("name") or "this node")
        send, send_later = logged_sends(link, conversations)
    commands = registry.build(mc, roles, send_later, extras={"state": state})
    internet = state.internet = InternetWatcher(internet_settings, state, admins, send,
                                                hint="internet reset" if "internet" in commands else None)
    for level in LEVELS[:-1]:
        names = [c.name for c in commands.values() if c.permission == level]
        if names:
            who = f"{len(admins)} admin(s)" if level == "admin" else "anyone" if level == "public" else "users"
            print(f"  {level} commands ({who}): {', '.join(names)}")
    print(f"  {DISABLED} commands (nobody): {', '.join(registry.disabled) or 'none'}")
    for warning in registry.warnings:
        print(f"Warning: {warning}")
    if not admins and any(c.permission == "admin" for c in commands.values()):
        print("Note: no admins in [admins] keys in config.toml, so nobody can use the admin commands.")
    defaults = ", ".join(f"{level} {describe_rate(rate)}" for level, rate in registry.limits.rates.items())
    print(f"Rate limits per sender and command: {defaults} (unless a command sets rate).")

    # Where everything is posted. A radio without the channel posts nothing,
    # so say so now (install.sh --check stops on "No alerts can be posted").
    channel = state.channel = alert_settings.channel
    try:
        print(f"Alerts go to the {channel} channel (slot {await channel_slot(mc, channel)}).")
    except NoChannel as e:
        print(f"Warning: {str(e)[0].upper()}{str(e)[1:]}. No alerts can be posted.")
    except RadioSilent:
        raise  # no use without it: stop, and start again
    except Exception as e:
        print(f"Warning: couldn't read the radio's channels ({e or type(e).__name__}).")
    team_log = await record_team_channels(mc, teams, state, conversations)

    # Setup that needs the radio, for commands that have any.
    for command in commands.values():
        try:
            note = await asyncio.wait_for(command.start(), command.timeout)
        except CommandError as e:
            print(f"Warning: {e}")
        except Exception as e:
            print(f"Warning: {command.name} could not get ready: {e or type(e).__name__}")
        else:
            if note:
                print(note)
    for command in commands.values():
        if not command.enabled and command.permission != DISABLED:
            print(f"Warning: {getattr(command, 'unconfigured', None) or f'{command.name} is not set up'}.")

    loop = asyncio.get_running_loop()
    # When each kind of advert last went out, scheduled or by hand.
    advert_times = state.store(ADVERTS_FILE)
    # kill -USR1 <pid> sends a flood advert, for a bot running without a terminal.
    with contextlib.suppress(AttributeError, NotImplementedError):  # no SIGUSR1 on Windows
        loop.add_signal_handler(signal.SIGUSR1,
                                lambda: link.in_background(send_advert(mc, True, "SIGUSR1", advert_times)))
    if advert_on_start:
        await advert_at_startup(mc, advert_flood, advert_times)
    tasks = []
    if advert_every_hours:
        # So admins' radios learn the node; the schedule carries on across restarts.
        wait = seconds_until_advert(advert_times, advert_every_hours, advert_flood)
        print(f"Sending a {'flood' if advert_flood else 'zero-hop'} advert every {advert_every_hours:g} hour(s); "
              f"next {'now' if not wait else 'in ' + wait_text(wait)}.")
        tasks.append(asyncio.create_task(advert_on_schedule(mc, advert_times, advert_every_hours, advert_flood)))
    if alert_settings.counties:
        alert_watcher = state.alert_watcher = AlertWatcher(mc, alert_settings, state)
        print(f"Watching NWS alerts for {alert_watcher.describe()}.")
        tasks.append(asyncio.create_task(alert_watcher.run()))
    else:
        print("Warning: no counties in [alerts] counties in config.toml, so no weather alerts will be posted.")
    alert_test = state.alert_test = AlertTest(mc, test_settings, state, alert_settings.counties, channel)
    if problem := alert_test.problem():
        raise SystemExit(f"{problem}. Shorten it.")
    if test_settings.weekly:
        print(f"Weekly alert test: {alert_test.describe()}.")
        tasks.append(asyncio.create_task(alert_test.run()))
    if internet_settings.every_hours and admins:
        print(f"Checking the internet {internet.describe()}.")
        tasks.append(asyncio.create_task(internet.run()))
    console = None
    if conversations is not None:
        basemap = Basemap(state.data_dir, alert_settings.counties)
        checkins = Checkins(state.store(CHECKINS_FILE), lambda: mc.contacts, basemap.near)
        checkin_channel = await open_checkin_channel(mc, checkins, checkin_setting)
        await name_channels(mc, conversations)
        team_checkins = [CheckinChannel(checkins, channel, slot, team=channel.name)
                         for slot, channel in (team_log.channels.items() if team_log else ())]
        for place in team_checkins:
            print(f"Team check-ins on the {place.channel} channel too.")
        listen_for_console(mc, conversations, link, checkin_channel, team_checkins, team_log)
        people = People(state.store(PEOPLE_FILE))
        tasks.append(asyncio.create_task(basemap.run()))
        chat = ConsoleChat(mc, link, conversations, team_log)
        actions = ConsoleActions(commands, link)
        radio = RadioControl(mc, chat, actions, conversations, channel, admins, teams)
        await radio.start()
        console = ConsoleServer(console_settings.port, lambda: {**chat.snapshot(), "actions": actions.snapshot(),
                                                                "radio": radio.snapshot(),
                                                                "checkins": checkins.snapshot(),
                                                                "checkin_channel": checkin_channel and str(
                                                                    checkin_channel.channel),
                                                                "teams": [{"name": team.name, "color": team.color,
                                                                           "checkins": any(
                                                                               p.channel == team.channel
                                                                               for p in team_checkins)}
                                                                          for team in teams],
                                                                "people": people.snapshot(),
                                                                "map": basemap.status()},
                                state.data_dir, send=chat.send, favorite=chat.favorite, command=actions.run,
                                radio=radio.do, clear_checkin=checkins.clear, basemap=lambda: basemap.body,
                                person=people.set)
        try:
            await console.start()
        except OSError as e:
            print(f"Warning: the console couldn't listen on 127.0.0.1:{console_settings.port} "
                  f"({e.strerror or e}); running without it. Set another [console] port.")
            console = None
        else:
            print(f"Console on http://127.0.0.1:{console.port}: open it with mesh-contingency-console.")
    elif checkin_setting is not None:
        print("Warning: [checkins] channel is set, but check-ins are taken only with the console on "
              "([console] enabled = true).")
    stop_console = watch_console(loop, lambda line: link.in_background(run_console_command(mc, line, advert_times)))
    if stop_console:
        print("Type help for console commands (advert, advert flood, contacts).")
    warn_if_shared(args.config.resolve())
    print("Listening for direct messages (Ctrl+C to quit)...")

    # Stop on SIGTERM (systemctl stop) as on Ctrl+C, when an admin sends
    # shutdown, or when the radio is lost for good: the library's few quick
    # reconnects failed, so exit with an error and let the service manager
    # start the bot again.
    stopping = asyncio.Event()
    lost = []

    async def on_disconnect(event):
        reason = (event.payload or {}).get("reason", "unknown")
        if reason != "manual_disconnect":
            lost.append(reason)
            print(f"Lost the radio ({reason}); stopping.", flush=True)
            stopping.set()

    with contextlib.suppress(NotImplementedError):  # not on Windows
        loop.add_signal_handler(signal.SIGTERM, stopping.set)
    mc.subscribe(EventType.DISCONNECTED, on_disconnect)
    # Someone messaged from the console is chatted with: no reply to what isn't a command.
    dispatcher = Dispatcher(commands, roles, send, registry.disabled,
                            chatting=conversations.is_chatting if conversations is not None else None)
    link.listen(dispatcher)

    async def stop_after(key, text):
        try:
            await send(key, text)
        finally:  # even if it couldn't be sent
            stopping.set()

    state.stop = lambda key, text: link.in_background(stop_after(key, text))
    state.listening_since = loop.time()
    await mc.start_auto_message_fetching()

    try:
        await stopping.wait()
    finally:
        for task in tasks:
            task.cancel()
        if stop_console:
            stop_console()
        if console is not None:
            await console.stop()
        with contextlib.suppress(AttributeError, NotImplementedError):
            loop.remove_signal_handler(signal.SIGUSR1)
            loop.remove_signal_handler(signal.SIGTERM)
        # A lost radio may not answer; don't hang on it, and disconnect even
        # if it didn't stop fetching.
        with contextlib.suppress(Exception):
            await asyncio.wait_for(mc.stop_auto_message_fetching(), DISCONNECT_SECONDS)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(mc.disconnect(), DISCONNECT_SECONDS)
    if lost:
        return 1
    print("Stopped.")
    return 0


def logged_sends(link, conversations):
    """link.send and link.send_later, adding each direct message to
    conversations as it's handed to the radio, and then whether it was
    delivered."""
    async def send(key, text, what="reply"):
        contact = link.mc.get_contact_by_key_prefix(key)
        entry = conversations.direct_sent(key, text, (contact or {}).get("adv_name"))
        delivered = await link.send(key, text, what=what)
        entry["status"] = "delivered" if delivered else "not delivered"
        return delivered

    def send_later(key, text, what="notice"):
        link.in_background(send(key, text, what=what))

    return send, send_later


async def name_channels(mc, conversations):
    """Learn the names of the radio's channel slots, for the console."""
    try:
        slots = await asyncio.wait_for(read_channels(mc), RADIO_SECONDS * 2)
    except Exception:
        return
    conversations.channel_names = {slot: name or f"slot {slot}" for slot, (name, key) in enumerate(slots)
                                   if name or any(key)}


async def join_team(mc, channel):
    """Join a team channel, adding it to the radio if it isn't there; its
    slot, or None."""
    try:
        slot = await channel_slot(mc, channel)
    except NoChannel as e:
        print(f"Warning: {str(e)[0].upper()}{str(e)[1:]}. Not on the {channel} team channel.")
        return None
    except RadioSilent:
        raise  # no use without it: stop, and start again
    except Exception as e:
        print(f"Warning: couldn't join the {channel} team channel ({e or type(e).__name__}).")
        return None
    print(f"Team channel {channel} (slot {slot}).")
    return slot


async def record_team_channels(mc, teams, state, conversations=None):
    """Join the [[teams]] channels and record what's said on them
    (team.TeamLog), filling their conversations in the console back in from
    the record; the TeamLog, or None if there's none. Call before the
    radio's messages are fetched, so the ones it kept while the bot was down
    are recorded too."""
    channels = {}
    for team in teams:
        slot = await join_team(mc, team.channel)
        if slot is not None:
            channels[slot] = team.channel
    if not channels or state.data_dir is None:
        return None
    node_name = mc.self_info.get("name") or "this node"
    try:
        team_log = TeamLog(state.data_dir / TEAM_DATA_DIR, channels, node_name)
        restored = {slot: team_log.recent(slot, conversations.keep) if conversations is not None else []
                    for slot in channels}
    except OSError as e:
        print(f"Warning: can't record the team channels ({e.strerror or e}).")
        return None
    for slot, entries in restored.items():
        if entries:
            conversations.restore(slot, entries)
    count = sum(map(len, restored.values()))
    where = team_log.path.relative_to(state.data_dir) if team_log.path else f"{TEAM_DATA_DIR}/"
    print(f"Recording the team channels in {where}" + (f"; {count} message(s) put back in the console."
                                                          if count else "."))

    async def on_channel(event):
        record_team(team_log.heard, event.payload or {})

    mc.subscribe(EventType.CHANNEL_MSG_RECV, on_channel)
    return team_log


async def open_checkin_channel(mc, checkins, channel):
    """The CheckinChannel for the [checkins] channel, adding a hashtag
    channel to the radio if it isn't there; None (and why, printed) if
    there's none."""
    if channel is None:
        print("No check-ins: set [checkins] channel in config.toml to take them on a channel.")
        return None
    try:
        slot = await channel_slot(mc, channel)
    except NoChannel as e:
        print(f"Warning: {str(e)[0].upper()}{str(e)[1:]}. No check-ins.")
        return None
    except RadioSilent:
        raise  # no use without it: stop, and start again
    except Exception as e:
        print(f"Warning: couldn't read the radio's channels ({e or type(e).__name__}); no check-ins.")
        return None
    print(f"Check-ins on the {channel} channel (slot {slot}).")
    return CheckinChannel(checkins, channel, slot)


def listen_for_console(mc, conversations, link, checkin_channel=None, team_checkins=(), team_log=None):
    """Keep the channel messages and the direct messages the radio receives
    in conversations, and check radios in and out on checkin_channel and
    team_checkins (the team channels'), answering there; an answer on a
    team channel goes in team_log too. Call before link.listen, so a message
    is kept before its reply."""
    places = [c for c in (checkin_channel, *team_checkins) if c is not None]

    async def answer(slot, reply):
        ok = False
        try:
            await post(mc, slot, [reply], conversations)
            ok = True
        finally:
            if team_log is not None:
                record_team(team_log.sent, slot, reply, ok)

    async def on_channel(event):
        payload = event.payload or {}
        conversations.channel_heard(payload)
        slot = payload.get("channel_idx")
        if slot not in conversations.channel_names:
            link.in_background(name_channels(mc, conversations))  # a channel added since startup
        for place in places:
            if place.slot == slot:
                sender, text = split_sender(payload.get("text", ""))
                reply = place.heard(slot, sender, text)
                if reply:
                    link.in_background(answer(slot, reply))

    async def on_direct(event):
        payload = event.payload or {}
        contact = mc.get_contact_by_key_prefix(payload.get("pubkey_prefix", ""))
        author = None
        if payload.get("txt_type") == ROOM_POST and payload.get("signature"):  # who wrote it, by key prefix
            writer = mc.get_contact_by_key_prefix(payload["signature"])
            author = (writer or {}).get("adv_name") or payload["signature"]
        conversations.direct_heard(payload, (contact or {}).get("adv_name"), author=author)

    mc.subscribe(EventType.CHANNEL_MSG_RECV, on_channel)
    mc.subscribe(EventType.CONTACT_MSG_RECV, on_direct)


def run():
    """Entry point for the mesh-contingency command."""
    try:
        code = asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
        return
    if code:
        raise SystemExit(code)
