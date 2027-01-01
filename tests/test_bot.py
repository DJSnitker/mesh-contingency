import asyncio
import contextlib
import io
import json
import os
import signal
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mesh_commands import MAX_PARTS, MAX_REPLY_LEN, Command, CommandError
from mesh_commands.dispatch import UNRECOGNIZED_COOLDOWN, UNRECOGNIZED_REPLY
from mesh_commands.testing import FakeMeshCore, event, full_key, make_contact
from meshcore import EventType
from meshcore.serial_cx import serial_asyncio

from mesh_contingency import bot
from mesh_contingency.web.launch import NoRedirect


async def echo(text, sender, ctx):
    """A plugin command for the tests: replies with its text, or nothing."""
    return f"{ctx.options.get('prefix', '')}{text}" if text else None


async def slow(text, sender, ctx):
    await asyncio.sleep(10)


async def long_error(text, sender, ctx):
    raise CommandError("nope " * 60)


class BrokenStart(Command):
    """A plugin command whose startup fails."""

    async def start(self):
        raise RuntimeError("radio said no")

    async def execute(self, text, sender):
        return "still works"


# Key prefixes, as direct messages carry them; the config holds full_key(prefix).
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


ADMIN_KEY = "adadadadadad"  # an admin
DANA = "d0d0d0d0d0d0"  # in contacts, not an admin
STRANGER = "ffeeddccbbaa"  # in contacts, not an admin

ADMINS = f'[admins]\nkeys = ["{full_key(ADMIN_KEY)}"]\n'
COMMANDS = """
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
"""
CONFIG = ADMINS + COMMANDS
TEAM = f'\n[[teams]]\nchannel = "team-comm"\nkey = "{"5a" * 16}"\ncolor = "green"\n'
CHECKINS = '\n[console]\nenabled = true\nport = 18737\n\n[checkins]\nchannel = "#net"\n'


class FindSerialPortTest(unittest.TestCase):
    def test_prefers_by_id_then_sorted_tty(self):
        ports = {"/dev/serial/by-id/*": ["/dev/serial/by-id/usb-radio"],
                 "/dev/ttyACM*": ["/dev/ttyACM1"], "/dev/ttyUSB*": ["/dev/ttyUSB0"]}
        with mock.patch("mesh_contingency.bot.glob.glob", side_effect=lambda p: ports[p]):
            self.assertEqual(bot.find_serial_port(), "/dev/serial/by-id/usb-radio")
        ports["/dev/serial/by-id/*"] = []
        with mock.patch("mesh_contingency.bot.glob.glob", side_effect=lambda p: ports[p]):
            self.assertEqual(bot.find_serial_port(), "/dev/ttyACM1")

    def test_none_found(self):
        with mock.patch("mesh_contingency.bot.glob.glob", return_value=[]):
            self.assertIsNone(bot.find_serial_port())


class OpenRadioTest(unittest.IsolatedAsyncioTestCase):
    async def lines(self, port, restart=False):
        """What connecting does to the serial port's DTR and RTS, in order."""
        found = []

        class Lines:
            def __setattr__(self, name, value):
                found.append((name, value))

        async def create(loop, protocol, *args, **kwargs):
            transport = mock.Mock(spec=serial_asyncio.SerialTransport, serial=Lines())
            protocol().connection_made(transport)
            return transport, None
        connection = bot.open_radio(port, 115200, restart).connection_manager.connection
        with mock.patch("meshcore.serial_cx.serial_asyncio.create_serial_connection", create):
            await connection.connect()
        return found

    async def test_an_adapters_dtr_is_let_go_after_rts(self):
        on = [("dtr", True), ("rts", False)]
        self.assertEqual(await self.lines("/dev/ttyUSB0"), [*on, ("dtr", False)])
        self.assertEqual(await self.lines("/dev/ttyACM0"), on)
        with mock.patch("os.path.realpath", return_value="/dev/ttyUSB1"):  # the link in /dev/serial/by-id
            self.assertEqual(await self.lines("/dev/serial/by-id/usb-radio"), [*on, ("dtr", False)])

    async def test_restarting_the_radio(self):
        self.assertEqual(await self.lines("/dev/ttyUSB0", restart=True), [("dtr", False), ("rts", False)])


class RunTest(unittest.TestCase):
    def test_runs_main(self):
        with mock.patch("mesh_contingency.bot.main", mock.AsyncMock(return_value=0)) as main:
            bot.run()
        main.assert_awaited_once()

    def test_a_lost_radio_exits_with_an_error(self):
        with mock.patch("mesh_contingency.bot.main", mock.AsyncMock(return_value=1)):
            with self.assertRaises(SystemExit) as stopped:
                bot.run()
        self.assertEqual(stopped.exception.code, 1)

    def test_ctrl_c_stops_cleanly(self):
        out = io.StringIO()
        with mock.patch("mesh_contingency.bot.main", mock.AsyncMock(side_effect=KeyboardInterrupt)), \
                contextlib.redirect_stdout(out):
            bot.run()
        self.assertIn("Stopped.", out.getvalue())

    def test_startup_errors_still_exit(self):
        with mock.patch("mesh_contingency.bot.main", mock.AsyncMock(side_effect=SystemExit("No serial device"))):
            with self.assertRaisesRegex(SystemExit, "No serial device"):
                bot.run()


class MainTest(unittest.IsolatedAsyncioTestCase):
    """Runs bot.main() against a fake radio and drives it with messages."""

    probe = mock.AsyncMock(return_value=None)  # the internet is up
    SILENCE = event(EventType.ERROR, {"reason": "no_event_received"})  # the library got no answer

    async def start(self, config=CONFIG, contacts=None, radio=None, users=None, config_file=None):
        """Start the bot with config.toml (and an old users.toml, if users
        is given) in a temporary folder, or with config_file from write_files."""
        self.radio = radio or FakeMeshCore(contacts if contacts is not None else
                                           {DANA: "Dana", ADMIN_KEY: "Admin", STRANGER: "Stranger"})
        config_file = config_file or self.write_files(config, users)

        self.clock = 1000.0
        self.out = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.out))
        clock = SimpleNamespace(monotonic=lambda: self.clock, time=time.time)
        self.enterContext(mock.patch("mesh_contingency.bot.time", clock))
        self.enterContext(mock.patch("mesh_commands.dispatch.time", clock))
        self.radio.connect = mock.AsyncMock()
        self.enterContext(mock.patch("mesh_contingency.bot.open_radio", return_value=self.radio))
        self.enterContext(mock.patch("sys.argv", ["mesh-contingency", "-p", "/dev/fake", "-c", str(config_file)]))

        # Never the real network, nor nmcli.
        self.enterContext(mock.patch("mesh_contingency.internet.internet_problem", self.probe))
        self.enterContext(mock.patch("mesh_contingency.commands.internet.reset_problem", return_value=None))

        self.task = asyncio.create_task(bot.main())
        listening = asyncio.create_task(self.radio.listening.wait())
        await asyncio.wait({self.task, listening}, return_when=asyncio.FIRST_COMPLETED)
        listening.cancel()
        if self.task.done():
            self.task.result()  # re-raise a startup failure
        self.addAsyncCleanup(self.stop)

    def write_files(self, config, users=None):
        """Write config.toml (and users.toml, if given) to a temporary folder
        and return the config's path."""
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config_file = self.folder / "config.toml"
        config_file.write_text(config)
        config_file.chmod(0o600)
        if users is not None:
            (self.folder / "users.toml").write_text(users)
        return config_file

    async def main_exits(self, config, error):
        """Check bot.main() stops with this error before connecting."""
        config_file = self.write_files(config)
        self.enterContext(mock.patch("sys.argv", ["mesh-contingency", "-p", "/dev/fake", "-c", str(config_file)]))
        connect = self.enterContext(mock.patch("mesh_contingency.bot.open_radio"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        with self.assertRaisesRegex(SystemExit, error):
            await bot.main()
        connect.assert_not_called()

    async def stop(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task

    def replies(self):
        return [text for _, text in self.radio.sent]

    async def wait_for_output(self, text):
        for _ in range(300):
            if text in self.out.getvalue():
                return
            await asyncio.sleep(0.01)
        self.fail(f"never printed {text!r}")

    # --- the console

    def console_request(self, path, message=None):
        """A request to the console through the link in console.url: GET, or
        POST message as JSON. Returns (status, the JSON answer)."""
        url = (self.folder / "console.url").read_text().strip()
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(url, timeout=5)
        except urllib.error.HTTPError as e:
            cookie = e.headers["Set-Cookie"].split(";")[0]
            e.close()
        headers = {"Cookie": cookie}
        body = None
        if message is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(message).encode()
        req = urllib.request.Request(url.split("?")[0] + path.lstrip("/"), data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, json.load(res)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    async def fetch_conversations(self):
        """The console's /api/conversations, through the link in console.url."""
        return (await asyncio.to_thread(self.console_request, "/api/conversations"))[1]

    async def console_send(self, to, text):
        return await asyncio.to_thread(self.console_request, "/api/send", {"to": to, "text": text})

    async def test_the_console_sends_and_chats(self):
        port = free_port()
        config = CONFIG.replace('help = { permission = "admin" }', 'help = { permission = "public" }')
        await self.start(config + f"\n[console]\nenabled = true\nport = {port}\n")
        data = await self.fetch_conversations()
        self.assertEqual(sorted(c["name"] for c in data["contacts"]), ["Admin", "Dana", "Stranger"])
        self.assertEqual(data["limits"]["direct"], MAX_REPLY_LEN)

        self.assertEqual(await self.console_send("dm" + DANA, "Are you on the net?"), (202, {"ok": True}))
        await self.wait_for_output(f"(message to {DANA} delivered)")
        self.assertEqual(self.radio.sent[-1], ("Dana", "Are you on the net?"))
        self.assertEqual(await self.console_send("ch0", "Net at 7"), (202, {"ok": True}))
        await self.wait_for_output("(message to Public sent)")
        self.assertEqual(self.radio.channel_sent, [(0, "Net at 7")])

        # Dana answers: chat, not a command, so no reply; a command still works.
        await self.radio.dm(DANA, "yes, on my way")
        await self.radio.dm(DANA, "alert hi")  # a command Dana may not run is chat too
        await self.radio.dm(DANA, "help")
        await self.radio.dm(STRANGER, "hello?")  # not chatted with
        await self.wait_for_output("unrecognized command; sending unrecognized reply")
        self.assertTrue(self.replies()[1].startswith("commands:"))
        self.assertEqual(self.replies()[2:], [UNRECOGNIZED_REPLY])
        self.assertEqual(self.out.getvalue().count("-> chat; no reply"), 2)

        data = await self.fetch_conversations()
        dana = next(c for c in data["direct"] if c["key"] == DANA)
        self.assertEqual([(m["text"], m["own"], m["status"]) for m in dana["messages"]], [
            ("Are you on the net?", True, "delivered"), ("yes, on my way", False, None),
            ("alert hi", False, None), ("help", False, None),
            ("commands: help, wx, forecast, verse. Send help <command> for usage", True, "delivered")])
        self.assertEqual([(m["text"], m["status"]) for m in data["channels"][0]["messages"]], [("Net at 7", "sent")])
        for text in ("Are you on the net?", "yes, on my way", "Net at 7"):
            self.assertNotIn(text, self.out.getvalue())

        status, answer = await self.console_send("dm" + DANA, "x" * (MAX_REPLY_LEN + 1))
        self.assertEqual(status, 400)
        self.assertIn("Too long", answer["error"])

    async def test_the_console_shows_channels_and_direct_messages(self):
        port = free_port()
        self.radio = FakeMeshCore({DANA: "Dana", ADMIN_KEY: "Admin", STRANGER: "Stranger"})
        self.radio.channels[1] = ("#wx-test", bytes(range(16)))
        await self.start(CONFIG + f"\n[console]\nenabled = true\nport = {port}\n", radio=self.radio)
        self.assertIn(f"Console on http://127.0.0.1:{port}: open it with mesh-contingency-console.",
                      self.out.getvalue())
        self.assertNotIn("key=", self.out.getvalue())  # the key stays in console.url, out of the log
        await self.radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 0, "text": "Sam: anyone up?",
                                                              "path_len": 2, "SNR": 6.25})
        await self.radio.dm(ADMIN_KEY, "alert Shelter open")
        data = await self.fetch_conversations()
        self.assertEqual(data["node"], "test-node")
        self.assertEqual([(c["slot"], c["name"]) for c in data["channels"]], [(0, "Public"), (1, "#wx-test")])
        self.assertEqual([(m["sender"], m["text"], m["own"], m["hops"]) for m in data["channels"][0]["messages"]],
                         [("Sam", "anyone up?", False, 2), ("test-node", "Shelter open", True, None)])
        (direct,) = data["direct"]
        self.assertEqual(direct["name"], "Admin")
        self.assertEqual([(m["text"], m["own"]) for m in direct["messages"]],
                         [("alert Shelter open", False), ("alert: posted to Public", True)])
        await self.stop()
        self.assertFalse((self.folder / "console.url").exists())

    async def test_a_channel_added_later_gets_its_name(self):
        port = free_port()
        await self.start(CONFIG + f"\n[console]\nenabled = true\nport = {port}\n")
        self.radio.channels[2] = ("#later", bytes(range(16)))
        await self.radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 2, "text": "Sam: hi"})
        for _ in range(50):
            data = await self.fetch_conversations()
            if any(c["name"] == "#later" for c in data["channels"]):
                break
            await asyncio.sleep(0.01)
        self.assertEqual([c["name"] for c in data["channels"]], ["Public", "#later"])

    async def test_without_the_console_nothing_is_kept(self):
        await self.start()
        self.assertNotIn(EventType.CHANNEL_MSG_RECV, self.radio.handlers)
        self.assertFalse((self.folder / "console.url").exists())

    async def test_a_taken_port_leaves_the_console_off(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            await self.start(CONFIG + f"\n[console]\nenabled = true\nport = {port}\n")
        self.assertIn(f"Warning: the console couldn't listen on 127.0.0.1:{port}", self.out.getvalue())
        self.assertIn("Listening for direct messages", self.out.getvalue())

    # --- startup and shutdown

    async def test_startup(self):
        await self.start()
        # Direct messages only: no channel messages.
        self.assertEqual(set(self.radio.handlers), {EventType.CONTACT_MSG_RECV, EventType.DISCONNECTED})
        self.assertTrue(self.radio.auto_update_contacts)
        out = self.out.getvalue()
        self.assertIn("  admin commands (1 admin(s)): help, alert, testalert, advert, status, internet, shutdown\n",
                      out)
        self.assertIn("  disabled commands (nobody): none\n", out)
        self.assertIn("  public commands (anyone): wx, forecast, verse\n", out)
        self.assertIn("Rate limits per sender and command: public 10/hour, user 30/hour, admin none", out)
        self.assertIn("Warning: no counties in [alerts] counties in config.toml, so no weather alerts will be "
                      "posted.", out)
        self.assertIn("Listening for direct messages", out)
        self.assertNotIn("Warning: config.toml has settings", out)
        self.assertEqual(self.radio.manual_add_calls, [])  # the radio's own setting is left alone

    async def test_counties_start_the_alert_watcher(self):
        self.enterContext(mock.patch("mesh_contingency.bot.AlertWatcher.run", mock.AsyncMock()))
        await self.start(CONFIG + '\n[alerts]\ncounties = ["Taylor, TX"]\n')
        out = self.out.getvalue()
        self.assertIn("Watching NWS alerts for 1 county (Taylor, TX) every 10 min to Public.", out)
        self.assertNotIn("no counties", out)

    async def test_weekly_test_is_scheduled(self):
        self.enterContext(mock.patch("mesh_contingency.bot.AlertTest.run", mock.AsyncMock()))
        await self.start(CONFIG + '\n[alert_test]\nweekly = "Wed 17:00"\ntimezone = "America/Chicago"\n')
        self.assertIn("Weekly alert test: Wednesday 17:00 America/Chicago to Public", self.out.getvalue())

    async def test_an_outage_is_reported_to_the_admins(self):
        self.probe = mock.AsyncMock(return_value="no connection")
        self.enterContext(mock.patch("mesh_contingency.internet.TRY_GAP", 0))
        await self.start()
        self.assertIn("Checking the internet every 1 hour(s), telling the admins if it's down.", self.out.getvalue())
        await self.wait_for_output("(internet notice to")
        self.assertEqual(self.radio.sent, [("Admin", "internet: down (no connection). No NWS alerts until it's back. "
                                                     "To try to fix it: internet reset")])

    async def test_internet_checks_can_be_turned_off(self):
        await self.start(CONFIG + "\n[internet]\nevery_hours = 0\n")
        self.assertNotIn("Checking the internet", self.out.getvalue())
        await self.radio.dm(ADMIN_KEY, "internet")
        self.assertEqual(self.replies(), ["internet: up"])

    async def test_bad_internet_section_stops_startup(self):
        await self.main_exits(CONFIG + "\n[internet]\nevery_hours = -1\n", "every_hours must be")

    async def test_channel_messages_are_ignored(self):
        await self.start()
        self.assertNotIn(EventType.CHANNEL_MSG_RECV, self.radio.handlers)

    async def test_a_right_clock_is_left_alone(self):
        await self.start()
        self.assertEqual([c for c, _ in self.radio.settings_calls], [])
        self.assertNotIn("radio's clock", self.out.getvalue())

    async def test_the_radios_clock_is_set_at_startup(self):
        radio = FakeMeshCore({ADMIN_KEY: "Admin"})
        radio.clock = time.time() - 4 * 3600 - 125  # after a reboot: it keeps no time
        await self.start(radio=radio)
        [(call, (when,))] = self.radio.settings_calls
        self.assertEqual(call, "set_time")
        self.assertAlmostEqual(when, time.time(), delta=5)
        self.assertIn("Set the radio's clock from the computer's: it was 4h 2m behind.\n", self.out.getvalue())

    async def test_a_clock_the_radio_wont_take_is_a_warning(self):
        radio = FakeMeshCore({ADMIN_KEY: "Admin"})
        radio.clock = 1000.0
        radio.settings_result = event(EventType.ERROR, {})
        await self.start(radio=radio)
        self.assertIn("Warning: couldn't set the radio's clock.\n", self.out.getvalue())
        self.assertFalse(self.task.done())  # it runs on

    async def test_public_is_found_at_startup(self):
        await self.start()
        self.assertIn("Alerts go to the Public channel (slot 0).", self.out.getvalue())
        self.assertEqual(self.radio.channels[1:], [("", bytes(16))] * 7)  # nothing added

    async def test_public_in_another_slot(self):
        radio = FakeMeshCore({ADMIN_KEY: "Admin"})
        radio.channels[0], radio.channels[3] = radio.channels[3], radio.channels[0]
        await self.start(radio=radio)
        self.assertIn("Alerts go to the Public channel (slot 3).", self.out.getvalue())
        await radio.dm(ADMIN_KEY, "alert hi")
        self.assertEqual(radio.channel_sent, [(3, "hi")])

    async def test_no_public_channel_is_a_warning_not_a_stop(self):
        radio = FakeMeshCore({ADMIN_KEY: "Admin"})
        radio.channels[0] = ("", bytes(16))
        await self.start(radio=radio)
        out = self.out.getvalue()
        self.assertIn("Warning: No Public channel on the radio; add MeshCore's Public channel back in its app. "
                      "No alerts can be posted.", out)
        self.assertIn("Listening for direct messages", out)
        self.assertEqual(radio.channels, [("", bytes(16))] * 8)  # nothing added
        await radio.dm(ADMIN_KEY, "alert hi")
        self.assertEqual(radio.channel_sent, [])
        self.assertEqual(radio.sent[-1][1], "alert: no Public channel on the radio; add MeshCore's Public channel "
                                            "back in its app; nothing posted")

    async def test_a_channel_of_its_own(self):
        await self.start(CONFIG.replace('alert = { permission = "admin" }',
                                        'alert = { permission = "admin", channel = "#old" }')
                         + '\n[alerts]\nchannel = "wx-test"\n')
        out = self.out.getvalue()
        self.assertIn("Warning: config.toml sets [commands.alert] channel, which is no longer used: [alerts] "
                      "channel picks the channel for the alerts, alert and testalert. Remove it.", out)
        self.assertIn("Added the #wx-test channel to the radio (slot 1).\n"
                      "Alerts go to the #wx-test channel (slot 1).", out)
        await self.radio.dm(ADMIN_KEY, "alert hi")
        await self.radio.dm(ADMIN_KEY, "testalert")
        self.assertEqual([slot for slot, _ in self.radio.channel_sent], [1, 1])
        self.assertEqual(self.radio.sent[-2][1], "alert: posted to #wx-test")
        self.assertTrue(self.radio.sent[-1][1].startswith("testalert: posted to #wx-test"), self.radio.sent)
        self.assertNotIn("#old", [name for name, _ in self.radio.channels])

    async def test_failed_start_is_a_warning(self):
        await self.start(CONFIG + '[commands.broken]\nhandler = "tests.test_bot:BrokenStart"\npermission = "public"\n')
        self.assertIn("Warning: broken could not get ready: radio said no", self.out.getvalue())
        await self.radio.dm(STRANGER, "broken")
        self.assertEqual(self.replies(), ["still works"])

    async def test_an_admin_sends_a_flood_advert(self):
        await self.start()
        before = len(self.radio.adverts)
        await self.radio.dm(ADMIN_KEY, "advert")
        self.assertEqual(self.radio.adverts[before:], [True])
        self.assertEqual(self.replies()[-1], "advert: sent a flood advert")
        await self.radio.dm(STRANGER, "advert")
        self.assertEqual(self.radio.adverts[before:], [True])  # a stranger can't
        self.assertEqual(self.replies()[-1], UNRECOGNIZED_REPLY)

    async def test_commands_missing_from_config_are_disabled(self):
        await self.start(CONFIG.replace('testalert = { permission = "admin" }\n', ""))
        out = self.out.getvalue()
        self.assertIn("disabled commands (nobody): testalert", out)
        self.assertIn("Warning: testalert has no [commands.testalert] section; disabled.", out)
        await self.radio.dm(ADMIN_KEY, "testalert")
        self.assertEqual(self.radio.channel_sent, [])
        self.assertEqual(self.replies(), [UNRECOGNIZED_REPLY])

    async def test_bad_permissions_stop_startup_before_connecting(self):
        await self.main_exits(CONFIG.replace('alert = { permission = "admin" }', 'alert = { permission = "boss" }'),
                              r"\[commands.alert\] has unknown permission 'boss'")

    async def test_shutdown_disconnects(self):
        await self.start()
        await self.stop()
        self.assertTrue(self.radio.disconnected)

    async def test_no_serial_port(self):
        self.enterContext(mock.patch("sys.argv", ["mesh-contingency", "-c", "/nonexistent.toml"]))
        self.enterContext(mock.patch("mesh_contingency.bot.find_serial_port", return_value=None))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        with self.assertRaisesRegex(SystemExit, "No serial device found"):
            await bot.main()

    async def connect(self, radio, answer_seconds=5):
        """bot.connect() with this radio. Returns what it returned, and
        whether it restarted the radio each time it opened the port."""
        radio.connect = mock.AsyncMock(return_value=None)  # no answer straight away
        self.enterContext(mock.patch("mesh_contingency.bot.ANSWER_SECONDS", answer_seconds))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        opened = self.enterContext(mock.patch("mesh_contingency.bot.open_radio", return_value=radio))
        try:
            return await bot.connect("/dev/fake", 115200), [call.args[2] for call in opened.call_args_list]
        except SystemExit as e:
            return str(e), [call.args[2] for call in opened.call_args_list]

    async def test_waits_for_a_radio_that_is_starting(self):
        radio = FakeMeshCore()
        ready = event(EventType.SELF_INFO)
        radio.commands.send_appstart = mock.AsyncMock(side_effect=[self.SILENCE, ready, ready])
        # It answers, goes quiet, and then answers for good.
        radio.commands.get_time = mock.AsyncMock(side_effect=[self.SILENCE, event(EventType.CURRENT_TIME, {"time": 1})])
        found, restarts = await self.connect(radio)
        self.assertIs(found, radio)
        self.assertEqual(restarts, [False])  # opened once: opening it again could restart it
        self.assertFalse(radio.disconnected)

    async def test_a_radio_that_never_answers(self):
        radio = FakeMeshCore()
        radio.commands.send_appstart = mock.AsyncMock(return_value=self.SILENCE)
        why, restarts = await self.connect(radio, answer_seconds=0.3)
        self.assertRegex(why, "^Could not connect to MeshCore device on /dev/fake")
        self.assertEqual(restarts, [False, True])
        self.assertTrue(radio.disconnected)

    async def test_a_radio_that_goes_quiet_while_starting_stops_the_bot(self):
        for config in ("", TEAM, CHECKINS):
            with self.subTest(config=config):
                radio = FakeMeshCore({ADMIN_KEY: "Admin"})
                radio.connect = mock.AsyncMock()
                get_channel, left = radio.commands.get_channel, [8 if config else 2]  # slots it answers for

                async def answers(slot, get_channel=get_channel, left=left):
                    left[0] -= 1
                    return await get_channel(slot) if left[0] >= 0 else self.SILENCE
                radio.commands.get_channel = answers
                out = io.StringIO()
                argv = ["mesh-contingency", "-p", "/dev/fake", "-c", str(self.write_files(CONFIG + config))]
                with mock.patch("sys.argv", argv), contextlib.redirect_stdout(out), \
                        mock.patch("mesh_contingency.bot.open_radio", return_value=radio), \
                        mock.patch("mesh_contingency.commands.internet.reset_problem", return_value=None), \
                        self.assertRaisesRegex(SystemExit, "^The radio stopped answering while starting"):
                    await bot.main()
                self.assertNotIn("delete a channel", out.getvalue())
                self.assertNotIn("Listening", out.getvalue())

    async def test_a_lost_radio_stops_the_bot_with_an_error(self):
        await self.start()
        await self.radio.deliver(EventType.DISCONNECTED, {"reason": "reconnect_failed"})
        self.assertEqual(await self.task, 1)  # so the service starts it again
        self.assertIn("Lost the radio (reconnect_failed); stopping.", self.out.getvalue())
        self.assertNotIn("Stopped.", self.out.getvalue())
        self.assertTrue(self.radio.disconnected)

    async def test_our_own_disconnect_isnt_a_lost_radio(self):
        await self.start()
        await self.radio.deliver(EventType.DISCONNECTED, {"reason": "manual_disconnect"})
        await asyncio.sleep(0)
        self.assertFalse(self.task.done())

    async def test_sigterm_stops_cleanly(self):
        await self.start()
        os.kill(os.getpid(), signal.SIGTERM)
        self.assertEqual(await self.task, 0)
        self.assertTrue(self.out.getvalue().endswith("Stopped.\n"))
        self.assertTrue(self.radio.disconnected)

    async def test_an_admin_shuts_it_down(self):
        self.enterContext(mock.patch("mesh_contingency.commands.shutdown.STARTUP_SECONDS", 0))
        await self.start()
        await self.radio.dm(STRANGER, "shutdown confirm")
        await self.radio.dm(ADMIN_KEY, "shutdown")
        await asyncio.sleep(0.05)
        self.assertFalse(self.task.done())
        await self.radio.dm(ADMIN_KEY, "shutdown confirm")
        # No error, so the service leaves it stopped.
        self.assertEqual(await asyncio.wait_for(self.task, 5), 0)
        self.assertEqual(self.replies()[0], UNRECOGNIZED_REPLY)
        self.assertEqual(self.replies()[-1],
                         "shutdown: stopping. No alerts until the bot is started at its computer")
        self.assertTrue(self.out.getvalue().endswith("Stopped.\n"))
        self.assertTrue(self.radio.disconnected)

    async def test_the_reply_goes_out_before_it_stops(self):
        self.enterContext(mock.patch("mesh_contingency.commands.shutdown.STARTUP_SECONDS", 0))
        await self.start()
        acked = asyncio.Event()

        async def slow_send(contact, text):
            await acked.wait()
            return event(EventType.MSG_SENT)

        self.radio.commands.send_msg_with_retry = slow_send
        await self.radio.dm(ADMIN_KEY, "shutdown confirm")
        await asyncio.sleep(0.05)
        self.assertFalse(self.task.done())
        acked.set()
        self.assertEqual(await asyncio.wait_for(self.task, 5), 0)

    async def test_it_stops_even_if_the_reply_fails(self):
        self.enterContext(mock.patch("mesh_contingency.commands.shutdown.STARTUP_SECONDS", 0))
        await self.start()
        self.radio.ack_result = None  # never acknowledged
        await self.radio.dm(ADMIN_KEY, "shutdown confirm")
        self.assertEqual(await asyncio.wait_for(self.task, 5), 0)

    async def test_a_shutdown_kept_by_the_radio_doesnt_stop_a_new_start(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "shutdown confirm")
        await asyncio.sleep(0.05)
        self.assertFalse(self.task.done())
        self.assertEqual(self.replies(),
                         ["shutdown: not stopping, the bot just started; send it again in a minute"])

    async def test_mesh_text_is_printed_with_control_codes_escaped(self):
        self.radio = FakeMeshCore({ADMIN_KEY: "Admin\x1b]0;owned\x07"})
        await self.start(radio=self.radio)
        await self.radio.dm(ADMIN_KEY, "help \x1b[2J")
        out = self.out.getvalue()
        self.assertNotIn("\x1b", out)
        self.assertIn("[adadadadadad Admin\\x1b]0;owned\\x07] help\n", out)

    async def test_a_config_others_can_change_is_warned_about(self):
        config_file = self.write_files(CONFIG)
        config_file.chmod(0o644)
        await self.start(config_file=config_file)
        self.assertIn(f"Warning: {config_file} can be read or changed by other accounts (mode 644); "
                      f"fix with: chmod 600 {config_file}", self.out.getvalue())

    async def test_no_warning_for_a_private_config(self):
        await self.start()
        self.assertNotIn("other accounts", self.out.getvalue())

    # --- adverts

    async def test_sigusr1_sends_a_flood_advert(self):
        await self.start()
        os.kill(os.getpid(), signal.SIGUSR1)
        await self.wait_for_output("Sent flood advert (SIGUSR1)")
        self.assertEqual(self.radio.adverts, [True, True])  # at startup, then the signal

    async def test_advert_at_startup_counts_toward_the_schedule(self):
        await self.start(CONFIG + "\n[advert]\nat_startup = true\nevery_hours = 12\nflood = false\n")
        self.assertEqual(self.radio.adverts, [False])
        out = self.out.getvalue()
        self.assertIn("Sent zero-hop advert (at startup)", out)
        self.assertIn("Sending a zero-hop advert every 12 hour(s); next in 12 h.", out)
        self.assertIn("last_zero_hop", (self.folder / "adverts.json").read_text())

    async def test_first_scheduled_advert_goes_out_at_once(self):
        await self.start(CONFIG + "\n[advert]\nevery_hours = 12\nat_startup = false\n")
        self.assertIn("Sending a flood advert every 12 hour(s); next now.", self.out.getvalue())
        await self.wait_for_output("Sent flood advert (scheduled)")
        self.assertEqual(self.radio.adverts, [True])

    async def test_a_flood_advert_at_startup_by_default(self):
        await self.start()
        self.assertEqual(self.radio.adverts, [True])
        self.assertIn("Sent flood advert (at startup)", self.out.getvalue())
        self.assertNotIn("advert every", self.out.getvalue())

    async def test_no_startup_advert_soon_after_another(self):
        config_file = self.write_files(CONFIG)
        (self.folder / "adverts.json").write_text(json.dumps({"last_flood": time.time() - 10 * 60}))
        await self.start(config_file=config_file)
        self.assertEqual(self.radio.adverts, [])  # a restart 10 minutes after the last one
        self.assertIn("No flood advert at startup: one went out 10 min ago.", self.out.getvalue())

    async def test_a_startup_advert_after_the_gap(self):
        config_file = self.write_files(CONFIG)
        (self.folder / "adverts.json").write_text(json.dumps({"last_flood": time.time() - 31 * 60}))
        await self.start(config_file=config_file)
        self.assertEqual(self.radio.adverts, [True])

    async def test_no_adverts_when_turned_off(self):
        await self.start(CONFIG + "\n[advert]\nat_startup = false\n")
        self.assertEqual(self.radio.adverts, [])
        self.assertNotIn("advert every", self.out.getvalue())

    async def test_bad_advert_section_stops_startup(self):
        await self.main_exits(CONFIG + "\n[advert]\nevery_hours = -1\n", "every_hours must be")

    # --- admins, and what older versions had

    async def test_no_admins(self):
        await self.start(COMMANDS)
        out = self.out.getvalue()
        self.assertIn("  admin commands (0 admin(s)): help, alert, testalert, advert, status, internet, shutdown\n",
                      out)
        self.assertIn("Note: no admins in [admins] keys in config.toml, so nobody can use the admin commands.", out)
        await self.radio.dm(ADMIN_KEY, "alert hello")
        self.assertEqual(self.radio.channel_sent, [])

    async def test_bad_admin_key_stops_startup(self):
        await self.main_exits('[admins]\nkeys = ["d0d0"]\n' + COMMANDS, r"\[admins\] keys: 'd0d0'\.\.\. is not a full")

    async def test_admins_from_an_old_users_file(self):
        await self.start(COMMANDS, users=f'[admin]\nkeys = ["{full_key(ADMIN_KEY)}"]\n\n[users.{full_key(DANA)}]\n'
                                         'name = "Dana"\n')
        self.assertIn("Warning: admins read from users.toml, which is otherwise no longer used: move them to "
                      "[admins] keys in config.toml.", self.out.getvalue())
        await self.radio.dm(ADMIN_KEY, "help")
        self.assertEqual(self.replies(),
                         ["commands: help, alert, testalert, advert, status, internet, wx, forecast, verse, shutdown. "
                          "Send help <command> for usage"])

    async def test_an_old_users_file_beside_admins(self):
        await self.start(users='[admin]\nkeys = []\n')
        self.assertIn("Warning: users.toml is no longer used; delete it once [admins] has every admin.",
                      self.out.getvalue())

    async def test_an_old_config_still_starts(self):
        old = CONFIG.replace("[commands]\n", '[commands]\narea = { permission = "public" }\n'
                             'msg = { permission = "user" }\n') + (
            '\n[backup]\nto = "x"\n\n[watch]\nenabled = true\n\n[console]\nremote = true\n\n'
            '[contacts]\nauto_add = ["chat"]\n\n[limits]\npublic_rate = "10/hour"\nemails_per_day = 50\n')
        await self.start(old)
        out = self.out.getvalue()
        self.assertIn("Warning: config.toml has settings for removed features, ignored: [backup], "
                      "[contacts], [watch], [limits] emails_per_day, [console] remote. Remove them (see "
                      "config.example.toml).", out)
        self.assertIn("Warning: [commands] lists commands that no longer exist, ignored: area, msg.", out)
        self.assertEqual(self.radio.manual_add_calls, [])  # [contacts] no longer changes the radio
        self.assertIn("Listening for direct messages", out)

    async def test_a_manual_add_radio_adds_the_admins(self):
        radio = FakeMeshCore({}, manual_add_contacts=True)
        await self.start(radio=radio)
        self.assertIn("adding the admins' radios when they advert", self.out.getvalue())
        await radio.deliver(EventType.NEW_CONTACT, make_contact(STRANGER, "Stranger"))
        await radio.deliver(EventType.NEW_CONTACT, make_contact(ADMIN_KEY, "Admin"))
        self.assertEqual([c["public_key"] for c in radio.added], [full_key(ADMIN_KEY)])
        await radio.dm(ADMIN_KEY, "help")
        self.assertEqual(radio.sent[-1][0], "Admin")

    # --- console logging

    async def test_logs_sender_key_and_name(self):
        await self.start()
        await self.radio.dm(DANA, "hi there")
        await self.radio.dm("123456789abc", "who am i")
        out = self.out.getvalue()
        self.assertIn(f"[{DANA} Dana] not a command", out)
        self.assertIn("[123456789abc] not a command", out)
        self.assertNotIn("hi there", out)  # what was sent isn't printed
        self.assertNotIn("who am i", out)
        self.assertNotIn(full_key(DANA), out)  # only the prefix is logged

    async def test_an_alerts_text_is_not_printed(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "alert Shelter open at the school")
        self.assertEqual(self.replies(), ["alert: posted to Public"])
        out = self.out.getvalue()
        self.assertIn(f"[{ADMIN_KEY} Admin] alert\n  -> running alert\n", out)
        self.assertNotIn("Shelter", out)
        self.assertNotIn("posted to", out)

    # --- unrecognized messages and the cooldown

    async def test_unrecognized_message_gets_reply(self):
        await self.start()
        await self.radio.dm(STRANGER, "hello")
        self.assertEqual(self.radio.sent, [("Stranger", UNRECOGNIZED_REPLY)])

    async def test_blank_message_gets_no_reply(self):
        await self.start()
        await self.radio.dm(STRANGER, "   ")
        self.assertEqual(self.radio.sent, [])

    async def test_unrecognized_cooldown_per_sender(self):
        await self.start()
        await self.radio.dm(STRANGER, "hello")
        await self.radio.dm(STRANGER, "anyone?")
        await self.radio.dm(STRANGER, "alert hi")  # denials share the same cooldown
        await self.radio.dm(DANA, "foo")  # a different sender is unaffected
        self.assertEqual(self.radio.sent, [("Stranger", UNRECOGNIZED_REPLY),
                                           ("Dana", UNRECOGNIZED_REPLY)])
        self.assertIn("not replying (replied within 300s)", self.out.getvalue())

        self.clock += UNRECOGNIZED_COOLDOWN
        await self.radio.dm(STRANGER, "hello again")
        self.assertEqual(self.radio.sent[-1], ("Stranger", UNRECOGNIZED_REPLY))

    # --- suggestions for mistyped commands

    async def test_an_admin_is_told_the_nearest_command(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "alret shelter open")
        await self.radio.dm(ADMIN_KEY, "alret shelter open")  # no cooldown on suggestions
        suggestion = ("Admin", "unknown command alret; did you mean alert? help lists yours")
        self.assertEqual(self.radio.sent, [suggestion] * 2)
        self.assertIn("unrecognized command; suggesting alert", self.out.getvalue())
        self.assertNotIn("shelter", self.replies()[0])  # only the first word is repeated

    async def test_others_get_no_suggestion(self):
        await self.start()
        await self.radio.dm(STRANGER, "hepl")
        self.assertEqual(self.radio.sent, [("Stranger", UNRECOGNIZED_REPLY)])

    async def test_nothing_close_gets_the_usual_reply(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "good morning everyone")
        self.assertEqual(self.replies(), [UNRECOGNIZED_REPLY])

    # --- permissions

    async def test_admin_commands_are_for_admins(self):
        await self.start()
        await self.radio.dm(STRANGER, "alert hi")
        self.assertEqual(self.radio.channel_sent, [])
        self.assertEqual(self.replies(), [UNRECOGNIZED_REPLY])
        self.assertIn("alert denied: sender not approved", self.out.getvalue())
        await self.radio.dm(ADMIN_KEY, "alert Shelter open")
        self.assertEqual(self.radio.channel_sent, [(0, "Shelter open")])
        self.assertEqual(self.radio.sent[-1], ("Admin", "alert: posted to Public"))

    async def test_testalert_posts_the_test_message(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "testalert")
        self.assertEqual(self.radio.channel_sent,
                         [(0, "TEST: this is a test of the weather alerts on this channel. No action needed.")])
        self.assertEqual(self.replies(), ["testalert: posted to Public"])

    async def test_rights_need_the_full_key_in_the_config(self):
        # A contact whose key shares the admin's prefix but differs after it.
        lookalike = ADMIN_KEY + "11" * 26
        await self.start(contacts={lookalike: "Admin"})
        await self.radio.dm(ADMIN_KEY, "alert hi")
        self.assertEqual(self.radio.channel_sent, [])
        self.assertEqual(self.replies(), [UNRECOGNIZED_REPLY])

    async def test_shared_prefix_identifies_nobody(self):
        # An impostor with the admin's prefix: neither contact gets rights,
        # whichever of them sent the message.
        impostor = ADMIN_KEY + "11" * 26
        await self.start(contacts={ADMIN_KEY: "Admin", impostor: "Admin"})
        await self.radio.dm(ADMIN_KEY, "alert hi")
        self.assertEqual(self.radio.channel_sent, [])
        out = self.out.getvalue()
        self.assertIn(f"(2 contacts share key prefix {ADMIN_KEY}; sender not identified; one is an admin, so "
                      "remove the impostor from the radio)", out)
        self.assertIn("alert denied: sender not approved", out)

    async def test_reply_goes_to_the_full_key(self):
        await self.start()
        sent_to = []
        original = self.radio.commands.send_msg_with_retry

        async def record(contact, text):
            sent_to.append(contact["public_key"])
            return await original(contact, text)

        self.radio.commands.send_msg_with_retry = record
        await self.radio.dm(ADMIN_KEY, "help")
        self.assertEqual(sent_to, [full_key(ADMIN_KEY)])

    async def test_a_new_contact_gets_rights_without_restart(self):
        # Messages from a node the bot hasn't loaded yet: refresh, then match.
        await self.start(contacts={})
        self.radio.stored[full_key(ADMIN_KEY)] = "Admin"
        await self.radio.dm(ADMIN_KEY, "help")
        self.assertEqual(self.replies(),
                         ["commands: help, alert, testalert, advert, status, internet, wx, forecast, verse, shutdown. "
                          "Send help <command> for usage"])

    async def test_rate_limit_replies_once_then_stays_silent(self):
        await self.start(CONFIG + '\n[limits]\nadmin_rate = "2/hour"\n')
        for _ in range(4):
            await self.radio.dm(ADMIN_KEY, "help")
        replies = self.replies()
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[2], "help: limit reached, try again in 60 min")
        out = self.out.getvalue()
        self.assertIn("  -> help limit reached (2/hour); replying once\n", out)
        self.assertIn("  -> help limit reached; not replying\n", out)

    # --- third-party commands, help and reply limits

    PLUGINS = """
[commands.echo]
handler = "tests.test_bot:echo"
permission = "public"
prefix = "> "

[commands.slow]
handler = "tests.test_bot:slow"
permission = "public"
timeout = 0.01

[commands.long_error]
handler = "tests.test_bot:long_error"
permission = "public"

[commands.missing]
handler = "no_such_module_xyz:thing"
permission = "public"
"""

    async def test_plugin_from_config(self):
        await self.start(CONFIG + self.PLUGINS)
        out = self.out.getvalue()
        self.assertIn("  public commands (anyone): wx, forecast, verse, echo, slow, long_error\n", out)
        self.assertIn("Warning: Could not load missing (no_such_module_xyz:thing)", out)
        await self.radio.dm(STRANGER, "echo hi there")
        self.assertEqual(self.replies(), ["> hi there"])
        self.assertNotIn("hi there", self.out.getvalue())  # neither the text nor the reply

    async def test_plugin_long_text_reply_is_split_and_capped(self):
        await self.start(CONFIG + self.PLUGINS)
        await self.radio.dm(STRANGER, "echo " + "word " * 400)
        replies = self.replies()
        self.assertEqual(len(replies), MAX_PARTS)
        self.assertTrue(replies[0].startswith(f"(1/{MAX_PARTS}) > word"))
        self.assertTrue(replies[-1].endswith("..."))
        self.assertTrue(all(len(r) <= MAX_REPLY_LEN for r in replies))

    async def test_plugin_with_no_reply(self):
        await self.start(CONFIG + self.PLUGINS)
        await self.radio.dm(STRANGER, "echo")
        self.assertEqual(self.radio.sent, [])
        self.assertIn("-> no reply", self.out.getvalue())

    async def test_command_timeout(self):
        await self.start(CONFIG + self.PLUGINS)
        await self.radio.dm(STRANGER, "slow")
        self.assertEqual(self.replies(), ["slow: timed out"])
        self.assertIn("slow timed out after 0.01s", self.out.getvalue())

    async def test_help_lists_only_allowed_commands(self):
        await self.start(CONFIG.replace('help = { permission = "admin" }', 'help = { permission = "public" }')
                         + self.PLUGINS)
        await self.radio.dm(STRANGER, "help")
        await self.radio.dm(ADMIN_KEY, "help")
        await self.radio.dm(STRANGER, "help alert")
        self.assertEqual(self.replies(), [
            "commands: help, wx, forecast, verse, echo, slow, long_error. Send help <command> for usage",
            "(1/2) commands: help, alert, testalert, advert, status, internet, wx, forecast, verse, shutdown, echo, "
            "slow, long_error. Send help",
            "(2/2) <command> for usage",
            "help: no command alert"])

    # --- command failures

    async def test_command_error_is_sent_back(self):
        await self.start()
        await self.radio.dm(ADMIN_KEY, "alert")
        self.assertEqual(self.replies(), ["usage: alert <message>"])
        self.assertIn("  alert: refused\n", self.out.getvalue())

    async def test_unexpected_error_sends_generic_failure(self):
        await self.start()
        with mock.patch("mesh_contingency.commands.alert.AlertCommand.execute",
                        mock.AsyncMock(side_effect=OSError("radio gone"))):
            await self.radio.dm(ADMIN_KEY, "alert Shelter open")
        self.assertEqual(self.replies(), ["alert: failed"])
        self.assertIn("alert failed: OSError\n", self.out.getvalue())
        self.assertNotIn("radio gone", self.out.getvalue())

    async def test_long_reply_is_truncated(self):
        await self.start(CONFIG + self.PLUGINS)
        await self.radio.dm(STRANGER, "long_error")
        (reply,) = self.replies()
        self.assertEqual(len(reply), MAX_REPLY_LEN)
        self.assertTrue(reply.startswith("nope nope"))
        self.assertTrue(reply.endswith("..."))

    # --- reply delivery

    async def test_reply_delivered_is_logged(self):
        await self.start()
        await self.radio.dm(STRANGER, "hello")
        self.assertIn(f"(reply to {STRANGER} delivered)", self.out.getvalue())

    async def test_reply_not_acknowledged_is_logged(self):
        await self.start()
        self.radio.ack_result = None
        await self.radio.dm(STRANGER, "hello")
        self.assertIn(f"(reply to {STRANGER} not acknowledged after retries)", self.out.getvalue())

    async def test_refreshes_contacts_for_unknown_sender(self):
        await self.start()
        self.radio.stored["c0ffeec0ffee"] = "LateNode"  # radio learned it after startup
        await self.radio.dm("c0ffeec0ffee", "hello")
        self.assertEqual(self.radio.get_contacts_calls, 1)
        self.assertEqual(self.radio.sent, [("LateNode", UNRECOGNIZED_REPLY)])

    async def test_no_contact_to_reply_to(self):
        await self.start()
        await self.radio.dm("c0ffeec0ffee", "hello")
        self.assertEqual(self.radio.sent, [])
        self.assertIn("(no contact c0ffeec0ffee to send reply to", self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
