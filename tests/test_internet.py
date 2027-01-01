import asyncio
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mesh_commands import MAX_REPLY_LEN, CommandError, Sender
from mesh_commands.testing import make_context

from mesh_contingency import internet
from mesh_contingency.commands.internet import InternetCommand
from mesh_contingency.internet import InternetSettings, InternetWatcher, ResetError, load_internet, pick_device
from mesh_contingency.state import State

ADMIN = Sender("Admin", "ad" * 32)
OTHER = "be" * 32


class SettingsTest(unittest.TestCase):
    def test_defaults_and_values(self):
        self.assertEqual(load_internet({}), InternetSettings(1, None))
        self.assertEqual(load_internet({"internet": {"every_hours": 0, "device": "eth0"}}),
                         InternetSettings(0, "eth0"))

    def test_mistakes(self):
        for section in ({"hours": 1}, {"every_hours": -1}, {"every_hours": 0.01}, {"every_hours": True},
                        {"device": ""}, {"device": "--help"}, {"device": 3}, "on"):
            with self.assertRaisesRegex(SystemExit, r"^\[internet\]"):
                load_internet({"internet": section})


class ProbeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(internet, "PROBE_SECONDS", 0.05))

    async def find(self, servers=(), names=None):
        """internet_problem() when only these servers answer, and names can't
        be looked up unless given."""
        async def connect(server, port):
            if server in servers:
                return None, mock.Mock()
            if server == internet.SERVERS[0]:
                await asyncio.sleep(10)
            raise OSError("unreachable")
        lookup = mock.AsyncMock(side_effect=OSError("no name") if names is None else [names] * 9)
        with mock.patch("asyncio.open_connection", connect), \
                mock.patch.object(asyncio.get_running_loop(), "getaddrinfo", lookup):
            return await internet.internet_problem()

    async def test_any_server_will_do(self):
        self.assertIsNone(await self.find(internet.SERVERS[-1:], names=[]))

    async def test_no_connection(self):
        self.assertEqual(await self.find(names=[]), "no connection")

    async def test_no_dns(self):
        self.assertEqual(await self.find(internet.SERVERS), "connected, but DNS isn't working")


class ResetConnectionTest(unittest.TestCase):
    """reset_connection against a fake nmcli."""

    DOWN = ["device disconnect wlan0", "device set wlan0 autoconnect yes"]

    def setUp(self):
        self.calls = []
        self.status = "wlan0:wifi:connected:u-1\nlo:loopback:connected (externally):u-2\np2p:wifi-p2p:disconnected:\n"
        self.fail = {}  # the start of a call -> how many times it fails
        self.enterContext(mock.patch.object(internet, "nmcli", self.nmcli))
        self.enterContext(mock.patch.object(internet, "default_devices", lambda: []))
        self.enterContext(mock.patch.object(internet, "UP_GAP", 0))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def nmcli(self, *args):
        if args[0] == "-t":
            return self.status
        call = " ".join(args)
        self.calls.append(call)
        for start, left in self.fail.items():
            if call.startswith(start) and left:
                self.fail[start] -= 1
                raise ResetError("nope")
        return ""

    def test_down_then_up(self):
        self.assertEqual(internet.reset_connection(), "wlan0")
        self.assertEqual(self.calls, [*self.DOWN, "connection up uuid u-1 ifname wlan0"])

    def test_already_down_is_only_brought_up(self):
        self.status = "wlan0:wifi:disconnected:\n"
        internet.reset_connection()
        self.assertEqual(self.calls, ["device connect wlan0"])

    def test_keeps_trying_to_bring_it_up(self):
        self.fail = {"connection up": 1, "device connect": 1}
        internet.reset_connection()
        self.assertEqual(self.calls, [*self.DOWN, "connection up uuid u-1 ifname wlan0", "device connect wlan0",
                                      "device connect wlan0"])

    def test_never_comes_up(self):
        self.fail = {"connection up": 1, "device connect": 9}
        with self.assertRaisesRegex(ResetError, "^wlan0 didn't come back up: nope$"):
            internet.reset_connection()

    def test_not_allowed(self):
        self.fail = {"device disconnect": 1}
        with self.assertRaisesRegex(ResetError, "^nope$"):
            internet.reset_connection()
        self.assertEqual(self.calls, self.DOWN)  # autoconnect is put right whatever happened

    def test_which_device(self):
        devices = {"eth0": ("ethernet", "connected", "u-1"), "wlan0": ("wifi", "connected", "u-2"),
                   "tun0": ("tun", "connected", "u-3"), "eth1": ("ethernet", "unavailable", "")}
        self.assertEqual(pick_device(devices, wanted="tun0"), "tun0")
        self.assertEqual(pick_device(devices, last="wlan0"), "wlan0")
        with mock.patch.object(internet, "default_devices", lambda: ["tun0", "eth0"]):  # a VPN over eth0
            self.assertEqual(pick_device(devices, last="wlan0"), "eth0")
        with self.assertRaisesRegex(ResetError, r"which device to reset \(eth0, wlan0\)"):
            pick_device(devices)
        with self.assertRaisesRegex(ResetError, "no network device wlan9"):
            pick_device(devices, wanted="wlan9")
        with self.assertRaisesRegex(ResetError, "no network device to reset"):
            pick_device({"lo": ("loopback", "connected (externally)", "u")})


class SystemTest(unittest.TestCase):
    def test_default_devices(self):
        routes = Path(self.enterContext(tempfile.TemporaryDirectory())) / "route"
        routes.write_text("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
                          "wlan0\t00000000\t0104A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
                          "eth0\t00000000\t0104A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
                          "wlan0\t0004A8C0\t00000000\t0001\t0\t0\t600\t00FCFFFF\t0\t0\t0\n")
        with mock.patch.object(internet, "ROUTES", routes):
            self.assertEqual(internet.default_devices(), ["eth0", "wlan0"])
        with mock.patch.object(internet, "ROUTES", routes / "missing"):
            self.assertEqual(internet.default_devices(), [])

    def test_nmcli_errors(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertIn("no NetworkManager", internet.reset_problem())
        failed = mock.Mock(returncode=4, stderr="Error: Not authorized.\nmore", stdout="")
        with mock.patch("subprocess.run", return_value=failed), self.assertRaisesRegex(ResetError, "^Not authorized.$"):
            internet.nmcli("device")

    def test_permission(self):
        with mock.patch.object(internet, "nmcli") as nmcli:
            nmcli.return_value = "org.freedesktop.NetworkManager.network-control:yes\n"
            self.assertIsNone(internet.reset_problem())
            nmcli.return_value = "org.freedesktop.NetworkManager.network-control:auth\n"
            self.assertIn("this account may not control the network", internet.reset_problem())


class WatcherTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = State(self.folder)
        self.problem = None  # what the probe finds
        self.blips = 0  # failed tries before that
        self.sent = []
        self.undelivered = set()
        self.reset = mock.Mock(return_value="wlan0")
        for name in ("TRY_GAP", "RESET_GAP"):
            self.enterContext(mock.patch.object(internet, name, 0))
        self.enterContext(mock.patch.object(internet, "default_devices", lambda: ["wlan0"]))
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.watcher = self.make_watcher()

    def make_watcher(self):
        async def probe():
            if self.blips:
                self.blips -= 1
                return "no connection"
            return self.problem

        async def send(key, text, what):
            self.assertLessEqual(len(text), MAX_REPLY_LEN)
            self.sent.append((key, text))
            return key not in self.undelivered
        return InternetWatcher(InternetSettings(), self.state, frozenset({ADMIN.public_key, OTHER}), send,
                               hint="internet reset", probe=probe, reset=self.reset)

    def told(self):
        sent, self.sent[:] = list(self.sent), []
        return sent

    async def test_up_says_nothing(self):
        await self.watcher.check()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.watcher.store.data, {"device": "wlan0"})

    async def test_a_blip_isnt_an_outage(self):
        self.blips = internet.TRIES - 1
        await self.watcher.check()
        self.assertEqual(self.sent, [])

    async def test_an_outage_is_told_once_and_then_that_its_back(self):
        self.problem = "no connection"
        await self.watcher.check()
        down = "internet: down (no connection). No NWS alerts until it's back. To try to fix it: internet reset"
        self.assertEqual(self.told(), [(ADMIN.public_key, down), (OTHER, down)])
        await self.watcher.check()
        self.state = State(self.folder)  # the bot restarts
        self.watcher = self.make_watcher()
        await self.watcher.check()
        self.assertEqual(self.sent, [])
        self.watcher.store.data["down_since"] -= 2 * 3600 + 1
        self.problem = None
        await self.watcher.check()
        back = "internet: back up (was down for 2h 0m)"
        self.assertEqual(self.told(), [(ADMIN.public_key, back), (OTHER, back)])
        await self.watcher.check()
        self.assertEqual(self.sent, [])

    async def test_an_undelivered_message_is_sent_again(self):
        self.problem = "connected, but DNS isn't working"
        self.undelivered = {OTHER}
        await self.watcher.check()
        self.told()
        self.watcher.store.data["down_since"] -= 25 * 3600
        await self.watcher.check()
        # Whole, though it's the longest it gets.
        self.assertEqual(self.told(), [(OTHER, "internet: down for 1d 1h (connected, but DNS isn't working). No NWS "
                                               "alerts until it's back. To try to fix it: internet reset")])
        self.problem = None
        await self.watcher.check()
        self.assertEqual([key for key, _ in self.sent], [ADMIN.public_key])  # the other never heard of it

    async def test_run_carries_on_after_a_failure(self):
        self.watcher.settings = InternetSettings(every_hours=0.00001)
        self.watcher.check = mock.AsyncMock(side_effect=[RuntimeError("disk full"), None, asyncio.CancelledError])
        with self.assertRaises(asyncio.CancelledError):
            await self.watcher.run()
        self.assertIn("Internet: disk full; checking again", self.out.getvalue())

    # --- the command

    def command(self):
        self.state.internet = self.watcher
        return InternetCommand(make_context("internet", admins={ADMIN.public_key}, extras={"state": self.state}))

    async def test_internet_checks_now(self):
        cmd = self.command()
        self.assertEqual(await cmd.execute("", ADMIN), "internet: up")
        self.problem = "no connection"
        self.assertEqual(await cmd.execute("", ADMIN),
                         "internet: down (no connection). To try to fix it: internet reset")
        with self.assertRaisesRegex(CommandError, r"^usage: internet \[reset\]$"):
            await cmd.execute("restart", ADMIN)

    async def test_reset_fixes_an_outage(self):
        self.problem = "no connection"
        await self.watcher.check()
        self.told()

        def fix(wanted, last):
            self.problem = None
            self.blips = 2  # not straight away
            return "wlan0"
        self.reset.side_effect = fix
        cmd = self.command()
        self.assertIn("the result follows", await cmd.execute("Reset", ADMIN))
        with self.assertRaisesRegex(CommandError, "already resetting"):  # e.g. a radio that missed the ack
            await cmd.execute("reset", ADMIN)
        self.assertEqual(await cmd.execute("", ADMIN), "internet: being reset now")
        await self.watcher._resetting
        self.assertEqual(self.reset.call_count, 1)
        self.assertEqual(self.sent, [(ADMIN.public_key, "internet: reset wlan0; it's up"),
                                     (OTHER, "internet: back up (was down briefly)")])
        self.assertFalse(self.watcher.resetting)

    async def test_reset_that_doesnt_help(self):
        self.problem = "no connection"
        await self.command().execute("reset", ADMIN)
        await self.watcher._resetting
        # Found down by the reset: the one who asked knows, the other is told.
        self.assertEqual([key for key, _ in self.sent], [ADMIN.public_key, OTHER])
        self.assertEqual(self.sent[0][1], "internet: reset wlan0; still down (no connection)")

    async def test_reset_that_fails(self):
        self.reset.side_effect = ResetError("x" * 200)
        await self.command().execute("reset", ADMIN)
        await self.watcher._resetting
        [(_, text)] = self.sent
        self.assertTrue(text.startswith("internet: up, but the reset failed: xxx"))

    async def test_a_check_waits_for_a_reset(self):
        self.problem = "no connection"
        await self.command().execute("reset", ADMIN)
        await asyncio.sleep(0)

        def fix(*args):
            self.problem = None
            return "wlan0"
        self.reset.side_effect = fix
        await self.watcher.check()
        await self.watcher._resetting
        self.reset.assert_called_once()

    async def test_admins_only_whatever_the_config_says(self):
        for sender in (Sender("Dana", "d0" * 32), Sender("d0d0d0d0d0d0", None)):
            with self.assertRaisesRegex(CommandError, "admins only"):
                await self.command().execute("reset", sender)
        self.reset.assert_not_called()

    async def test_startup_warns_if_reset_wont_work(self):
        with mock.patch("mesh_contingency.commands.internet.reset_problem", return_value="no nmcli"):
            with self.assertRaisesRegex(CommandError, "^internet reset won't work: no nmcli$"):
                await self.command().start()


if __name__ == "__main__":
    unittest.main()
