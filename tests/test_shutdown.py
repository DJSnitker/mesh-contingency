import asyncio
import unittest

from mesh_commands import MAX_REPLY_LEN, CommandError, Sender
from mesh_commands.testing import make_context

from mesh_contingency.commands.shutdown import STARTUP_SECONDS, ShutdownCommand
from mesh_contingency.state import State

ADMIN = Sender("Admin", "ad" * 32)


class ShutdownCommandTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stops = []
        self.state = State()
        self.state.stop = lambda key, text: self.stops.append((key, text))
        self.state.listening_since = asyncio.get_running_loop().time() - STARTUP_SECONDS - 1
        self.cmd = ShutdownCommand(make_context("shutdown", admins={ADMIN.public_key}, extras={"state": self.state}))

    async def test_alone_it_only_says_what_it_does(self):
        for _ in range(2):  # sent again, e.g. by a radio that missed the ack
            reply = await self.cmd.execute("", ADMIN)
            self.assertIn("To do it: shutdown confirm", reply)
            self.assertLessEqual(len(reply), MAX_REPLY_LEN)
        self.assertEqual(self.stops, [])

    async def test_confirm_stops_the_bot(self):
        self.assertIsNone(await self.cmd.execute(" Confirm ", ADMIN))  # the bot sends the reply
        [(key, text)] = self.stops
        self.assertEqual(key, ADMIN.public_key)
        self.assertLessEqual(len(text), MAX_REPLY_LEN)

    async def test_anything_else_is_a_mistake(self):
        with self.assertRaisesRegex(CommandError, "^usage: shutdown confirm$"):
            await self.cmd.execute("now", ADMIN)
        self.assertEqual(self.stops, [])

    async def test_not_just_after_starting(self):
        self.state.listening_since = asyncio.get_running_loop().time() - STARTUP_SECONDS + 5
        with self.assertRaisesRegex(CommandError, "the bot just started"):
            await self.cmd.execute("confirm", ADMIN)
        self.state.stop = None  # not listening yet
        with self.assertRaisesRegex(CommandError, "the bot just started"):
            await self.cmd.execute("confirm", ADMIN)
        self.assertEqual(self.stops, [])

    async def test_admins_only_whatever_the_config_says(self):
        for sender in (Sender("Dana", "d0" * 32), Sender("d0d0d0d0d0d0", None)):
            with self.assertRaisesRegex(CommandError, "admins only"):
                await self.cmd.execute("confirm", sender)
        self.assertEqual(self.stops, [])


if __name__ == "__main__":
    unittest.main()
