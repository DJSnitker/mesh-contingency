import asyncio
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mesh_commands import CommandError, MeshLink
from mesh_commands.testing import FakeMeshCore, event, make_context
from meshcore import EventType

from mesh_contingency import actions
from mesh_contingency.actions import ConsoleActions
from mesh_contingency.commands.advert import AdvertCommand
from mesh_contingency.state import State


class Slow:
    """A command that waits until it's let go."""

    name = "status"
    enabled = True
    timeout = 5

    def __init__(self):
        self.go = asyncio.Event()

    async def execute(self, text, sender):
        await self.go.wait()
        return "status: fine"


class ConsoleActionsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.radio = FakeMeshCore()
        self.link = MeshLink(self.radio)
        advert = AdvertCommand(make_context("advert", radio=self.radio, extras={"state": State(self.folder)}))
        self.status = Slow()
        self.commands = {"advert": advert, "status": self.status, "help": SimpleNamespace(name="help", enabled=True)}
        self.actions = ConsoleActions(self.commands, self.link)

    async def settle(self):
        while self.link._background:
            await asyncio.gather(*self.link._background)

    async def test_only_the_buttons_turned_on(self):
        self.assertEqual(self.actions.available(), ["advert", "status"])  # not help; testalert isn't on
        self.assertEqual(self.actions.run("testalert"), "That command isn't turned on for this node.")
        self.assertEqual(self.actions.run("help"), "That command isn't turned on for this node.")
        self.status.enabled = False
        self.assertEqual(self.actions.available(), ["advert"])
        self.assertEqual(self.actions.snapshot(), {"available": ["advert"], "runs": []})

    async def test_runs_and_shows_the_reply(self):
        self.assertIsNone(self.actions.run("advert"))
        self.assertEqual(self.actions.snapshot()["runs"][0]["status"], "running")
        await self.settle()
        run = self.actions.snapshot()["runs"][0]
        self.assertEqual((run["title"], run["status"], run["messages"]),
                         ("Advert", "done", ["advert: sent a flood advert"]))
        self.assertEqual(self.radio.adverts, [True])
        self.assertIn("Sent flood advert (advert from the console)", self.out.getvalue())
        self.assertIn("[console] advert", self.out.getvalue())
        self.assertNotIn("advert: sent", self.out.getvalue())  # the log never has the reply

    async def test_a_zero_hop_advert(self):
        self.assertIsNone(self.actions.run("advert", "ZERO"))
        await self.settle()
        run = self.actions.snapshot()["runs"][0]
        self.assertEqual((run["title"], run["messages"]), ("Advert (zero-hop)", ["advert: sent a zero-hop advert"]))
        self.assertIsNone(self.actions.run("advert", "everywhere"))  # anything else: the usual flood
        await self.settle()
        self.assertEqual(self.radio.adverts, [False, True])

    async def test_a_refusal_shows_why(self):
        self.radio.advert_result = event(EventType.ERROR, {"reason": "busy"})
        self.actions.run("advert")
        await self.settle()
        run = self.actions.snapshot()["runs"][0]
        self.assertEqual((run["status"], run["messages"]),
                         ("failed", ["advert: the radio refused the advert; try again"]))

    async def test_one_at_a_time_newest_first(self):
        self.assertIsNone(self.actions.run("status"))
        self.assertEqual(self.actions.run("status"), "Status is already running.")
        self.assertIsNone(self.actions.run("advert"))  # another command may run meanwhile
        self.status.go.set()
        await self.settle()
        runs = self.actions.snapshot()["runs"]
        self.assertEqual([(r["title"], r["status"]) for r in runs], [("Advert", "done"), ("Status", "done")])
        self.assertEqual(runs[1]["messages"], ["status: fine"])
        self.assertIsNone(self.actions.run("status"))  # done, so it may run again
        await self.settle()

    async def test_keeps_the_newest(self):
        self.status.go.set()
        for _ in range(actions.KEEP + 3):
            self.actions.run("status")
            await self.settle()
        ids = [r["id"] for r in self.actions.snapshot()["runs"]]
        self.assertEqual(ids, list(range(actions.KEEP + 3, 3, -1)))


class WxTest(unittest.IsolatedAsyncioTestCase):
    async def test_wx_gets_what_was_typed(self):
        heard = []

        class Wx:
            name, enabled, timeout = "wx", True, 5

            async def execute(self, text, sender):
                heard.append(text)
                return f"{text} Clear, 0% precip 6h"

        link = MeshLink(FakeMeshCore())
        console = ConsoleActions({"wx": Wx()}, link)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(console.available(), ["wx"])
            self.assertEqual(console.run("wx"), "Type a zipcode or a county and state.")
            self.assertEqual(console.run("wx", "   "), "Type a zipcode or a county and state.")
            self.assertEqual(console.run("wx", "x" * (actions.MAX_TEXT + 1)),
                             f"That's too long: at most {actions.MAX_TEXT} characters.")
            self.assertIsNone(console.run("wx", "  Taylor,   TX "))
            while link._background:
                await asyncio.gather(*link._background)
        self.assertEqual(heard, ["Taylor, TX"])
        run = console.snapshot()["runs"][0]
        self.assertEqual((run["title"], run["status"], run["messages"]),
                         ("Weather for Taylor, TX", "done", ["Taylor, TX Clear, 0% precip 6h"]))
        self.assertNotIn("Taylor", out.getvalue())  # the log never has the place

    async def test_other_commands_ignore_text(self):
        heard = []

        class Status:
            name, enabled, timeout = "status", True, 5

            async def execute(self, text, sender):
                heard.append(text)
                return "status: fine"

        link = MeshLink(FakeMeshCore())
        console = ConsoleActions({"status": Status()}, link)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(console.run("status", "now"))
            while link._background:
                await asyncio.gather(*link._background)
        self.assertEqual(heard, [""])


class StartTest(unittest.IsolatedAsyncioTestCase):
    async def test_any_work_shows_as_a_run(self):
        link = MeshLink(FakeMeshCore())
        console = ConsoleActions({}, link)

        async def fine():
            return True, ["it went"]

        async def breaks():
            raise RuntimeError("radio gone")

        self.assertIsNone(console.start("a", "First", fine))
        self.assertIsNone(console.start("b", "Second", breaks))
        while link._background:
            await asyncio.gather(*link._background)
        runs = console.snapshot()["runs"]
        self.assertEqual([(r["title"], r["status"], r["messages"]) for r in runs],
                         [("Second", "failed", ["Second: failed (radio gone)"]), ("First", "done", ["it went"])])


class RefusingCommandTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_command_error_is_its_reply(self):
        class Refuses:
            name, enabled, timeout = "testalert", True, 5

            async def execute(self, text, sender):
                raise CommandError("testalert: no channel; nothing posted")

        link = MeshLink(FakeMeshCore())
        console = ConsoleActions({"testalert": Refuses()}, link)
        with contextlib.redirect_stdout(io.StringIO()):
            console.run("testalert")
            while link._background:
                await asyncio.gather(*link._background)
        run = console.snapshot()["runs"][0]
        self.assertEqual((run["status"], run["messages"]), ("failed", ["testalert: no channel; nothing posted"]))
