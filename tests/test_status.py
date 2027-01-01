import asyncio
import time
import unittest
import zoneinfo
from unittest import mock

from mesh_commands import MAX_REPLY_LEN, CommandError, Sender
from mesh_commands.testing import FakeMeshCore, event, make_context
from meshcore import EventType

from mesh_contingency.alerts import AlertSettings, AlertTest, AlertWatcher, TestSettings
from mesh_contingency.commands import status
from mesh_contingency.commands.status import StatusCommand
from mesh_contingency.internet import InternetSettings, InternetWatcher
from mesh_contingency.state import State, ago, duration

ADMIN = Sender("Admin", "ad" * 32)


class TimeTextTest(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(duration(59), "0m")
        self.assertEqual(duration(3 * 3600 + 5 * 60), "3h 5m")
        self.assertEqual(duration(2 * 86400 + 3 * 3600), "2d 3h")

    def test_ago(self):
        self.assertEqual(ago(100, now=130), "just now")
        self.assertEqual(ago(0, now=300), "5m ago")
        self.assertEqual(ago(0, now=7200), "2h ago")
        self.assertEqual(ago(0, now=3 * 86400), "3d ago")


class StatusTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.radio = FakeMeshCore({"a1a1": "Alice", "b0b0": "Bob"})
        self.radio.self_info["name"] = "Node"
        self.state = State()
        self.status = StatusCommand(make_context("status", radio=self.radio, extras={"state": self.state}))

    async def reply(self):
        result = await self.status.execute("", ADMIN)
        for message in result.reply:
            self.assertLessEqual(len(message), MAX_REPLY_LEN)
        self.assertEqual(result.console, "; ".join(result.reply))
        return result.console

    async def test_a_quiet_node(self):
        self.state.started = time.time() - 3 * 3600 - 300
        text = await self.reply()
        for part in ["status: up 3h 5m", "radio Node (Test Board v1.9)", "radio up 1d 2h", "battery 4.05V",
                     "contacts 2/350", "channel Public", "alerts off (no counties)", "no flood advert yet"]:
            self.assertIn(part, text)
        self.assertNotIn("test", text)

    async def test_alerts_test_and_advert(self):
        settings = AlertSettings(("Taylor, TX", "Jones, TX"), channel="#wx-test")
        self.state.channel = "#wx-test"
        watcher = self.state.alert_watcher = AlertWatcher(self.radio, settings, self.state)
        self.assertIn("alerts 2 counties, not checked yet", await self.reply())
        watcher.last_check = time.time() - 600
        watcher.problem = "timed out"
        watcher.unmapped = {"Jones, TX": "no such county"}
        text = await self.reply()
        self.assertIn("channel #wx-test", text)
        self.assertIn("alerts 2 counties, checked 10m ago, last check failed: timed out, not looked up: Jones, TX",
                      text)

        chicago = zoneinfo.ZoneInfo("America/Chicago")
        test = self.state.alert_test = AlertTest(self.radio, TestSettings("TEST", (2, 17, 0), chicago), self.state)
        self.assertIn("no test yet", await self.reply())
        test.store.data["last_test"] = time.time() - 2 * 86400
        self.state.store("adverts.json").data["last_flood"] = time.time() - 7200
        text = await self.reply()
        self.assertIn("last test 2d ago", text)
        self.assertRegex(text, r"next test Wed 5:00PM C[DS]T")
        self.assertIn("last flood advert 2h ago", text)

    async def test_internet(self):
        probe = mock.AsyncMock(side_effect=[None, "no connection"])
        self.state.internet = InternetWatcher(InternetSettings(), self.state, frozenset(), None, probe=probe)
        self.assertIn("internet up; ", await self.reply())
        self.state.internet.store.data["down_since"] = time.time() - 7500
        self.assertIn("internet down for 2h 5m (no connection); ", await self.reply())

    async def test_radio_that_does_not_answer(self):
        async def never():
            await asyncio.sleep(10)
        self.radio.commands.send_device_query = never
        self.radio.stats_result = event(EventType.ERROR)
        self.radio.battery_result = event(EventType.ERROR)
        old, status.RADIO_SECONDS = status.RADIO_SECONDS, 0.01
        try:
            text = await self.reply()
        finally:
            status.RADIO_SECONDS = old
        self.assertIn("radio Node; contacts 2", text)
        self.assertNotIn("battery", text)

    async def test_no_radio(self):
        self.status = StatusCommand(make_context("status", extras={"state": self.state}))
        self.assertIn("no radio", await self.reply())

    async def test_takes_no_arguments(self):
        with self.assertRaisesRegex(CommandError, "^usage: status$"):
            await self.status.execute("now", ADMIN)


if __name__ == "__main__":
    unittest.main()
