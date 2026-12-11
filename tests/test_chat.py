import asyncio
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from mesh_commands import MAX_REPLY_LEN, MeshLink
from mesh_commands.testing import FakeMeshCore, event, full_key
from meshcore import EventType

from mesh_contingency import chat
from mesh_contingency.alerts import message_limit
from mesh_contingency.chat import ConsoleChat
from mesh_contingency.conversations import Conversations

DANA = "d0d0d0d0d0d0"
RELAY = "a1a1a1a1a1a1"
SAM = "5a5a5a5a5a5a"


class ConsoleChatTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.radio = FakeMeshCore({DANA: "Dana", RELAY: "Hilltop", SAM: "Sam"})
        self.radio.details = {
            full_key(DANA): {"last_advert": 2000, "out_path_len": 2},
            full_key(RELAY): {"type": 2, "last_advert": 3000, "out_path_len": 0},
            full_key(SAM): {"last_advert": 0},
        }
        self.convos = Conversations(node_name="test-node")
        self.convos.channel_names = {0: "Public", 3: "#wx-test"}
        self.link = MeshLink(self.radio)
        self.chat = ConsoleChat(self.radio, self.link, self.convos)

    async def settle(self):
        while self.link._background:
            await asyncio.gather(*self.link._background)

    def messages(self, convo_id):
        snap = self.convos.snapshot()
        return next(c for c in snap["channels"] + snap["direct"] if c["id"] == convo_id)["messages"]

    # --- what the page is shown

    def test_contacts_most_recently_heard_first(self):
        contacts = self.chat.contacts()
        self.assertEqual([(c["name"], c["type"], c["heard"], c["hops"], c["can_message"], c["favorite"])
                          for c in contacts],
                         [("Hilltop", "repeater", 3000, 0, False, False), ("Dana", "chat", 2000, 2, True, False),
                          ("Sam", "chat", None, None, True, False)])
        self.assertEqual((contacts[1]["id"], contacts[1]["key"]), ("dm" + DANA, DANA))

    def test_where_contacts_say_they_are(self):
        self.radio.details[full_key(RELAY)].update(adv_lat=32.4512345678, adv_lon=-99.7312345678)
        self.radio.details[full_key(DANA)].update(adv_lat=0.0, adv_lon=0.0)  # doesn't share it
        self.radio.details[full_key(SAM)].update(adv_lat=123.0, adv_lon=-99.0)  # not a place
        spots = {c["name"]: (c["lat"], c["lon"]) for c in self.chat.contacts()}
        self.assertEqual(spots, {"Hilltop": (32.451235, -99.731235), "Dana": (None, None), "Sam": (None, None)})

    async def test_snapshot_has_the_contacts_and_limits(self):
        snap = self.chat.snapshot()
        self.assertEqual(snap["node"], "test-node")
        self.assertEqual(len(snap["contacts"]), 3)
        self.assertEqual(snap["limits"], {"channel": message_limit(self.radio), "direct": MAX_REPLY_LEN})

    async def test_contacts_are_asked_for_now_and_then(self):
        clock = [1000.0]
        with mock.patch("mesh_contingency.chat.time", SimpleNamespace(monotonic=lambda: clock[0])):
            self.chat = ConsoleChat(self.radio, self.link, self.convos)
            self.chat.snapshot()
            await self.settle()
            self.assertEqual(self.radio.get_contacts_calls, 0)
            clock[0] += chat.CONTACTS_EVERY
            self.chat.snapshot()
            self.chat.snapshot()
            await self.settle()
        self.assertEqual(self.radio.get_contacts_calls, 1)

    # --- sending

    async def test_to_a_channel(self):
        self.assertIsNone(self.chat.send("ch3", "  Net at 7 tonight  "))
        self.assertEqual(self.messages("ch3")[0]["status"], "sending")
        await self.settle()
        self.assertEqual(self.radio.channel_sent, [(3, "Net at 7 tonight")])
        (message,) = self.messages("ch3")
        self.assertEqual((message["sender"], message["text"], message["own"], message["status"]),
                         ("test-node", "Net at 7 tonight", True, "sent"))
        out = self.out.getvalue()
        self.assertIn("[console] message to #wx-test (16 chars)\n  (message to #wx-test sent)", out)
        self.assertNotIn("Net at 7", out)

    async def test_a_channel_message_the_radio_refuses(self):
        self.radio.channel_result = event(EventType.ERROR, {"reason": "busy"})
        self.chat.send("ch0", "hello")
        await self.settle()
        self.assertEqual(self.messages("ch0")[0]["status"], "failed")
        self.assertIn("not sent: the radio refused it", self.out.getvalue())

    async def test_the_team_channel_is_recorded(self):
        recorded = []
        self.chat.team_log = SimpleNamespace(sent=lambda slot, text, ok: slot == 3 and not recorded.append((text, ok)))
        self.chat.send("ch3", "Net at 7")
        await self.settle()
        self.radio.channel_result = event(EventType.ERROR, {"reason": "busy"})
        self.chat.send("ch3", "lost")
        self.chat.send("ch0", "not the team's")
        await self.settle()
        self.assertEqual(recorded, [("Net at 7", True), ("lost", False)])

    async def test_to_a_contact(self):
        self.assertIsNone(self.chat.send("dm" + DANA.upper(), "Are you on the net?"))
        await self.settle()
        self.assertEqual(self.radio.sent, [("Dana", "Are you on the net?")])
        (message,) = self.messages("dm" + DANA)
        self.assertEqual((message["text"], message["own"], message["status"]), ("Are you on the net?", True,
                                                                                 "delivered"))
        self.assertTrue(self.convos.is_chatting(DANA))
        self.assertFalse(self.convos.is_chatting(SAM))
        out = self.out.getvalue()
        self.assertIn(f"[console] message to {DANA} Dana (19 chars)\n  (message to {DANA} delivered)", out)
        self.assertNotIn("Are you", out)

    async def test_not_delivered(self):
        self.radio.ack_result = None
        self.chat.send("dm" + DANA, "hello")
        await self.settle()
        self.assertEqual(self.messages("dm" + DANA)[0]["status"], "not delivered")

    def test_refused(self):
        too_long_channel = "x" * (message_limit(self.radio) + 1)
        for to, text, why in (
                ("ch0", "   ", "Type a message first."),
                ("ch5", "hi", "That channel isn't on the radio."),
                ("ch0", too_long_channel, f"at most {message_limit(self.radio)}"),
                ("dm" + DANA, "x" * (MAX_REPLY_LEN + 1), f"at most {MAX_REPLY_LEN}"),
                ("dm" + RELAY, "hi", "Only companion radios and room servers can be messaged from here, not a "
                                     "repeater."),
                ("dm" + "bb" * 6, "hi", "That contact isn't on the radio any more."),
                ("dmd0d0", "hi", "Pick a contact."),
                ("dm" + "zz" * 6, "hi", "Pick a contact."),
                ("chx", "hi", "Pick a channel or a contact."),
                ("", "hi", "Pick a channel or a contact.")):
            with self.subTest(to=to):
                self.assertIn(why, self.chat.send(to, text))
        self.assertEqual(self.convos.snapshot()["direct"], [])
        self.assertTrue(all(not c["messages"] for c in self.convos.snapshot()["channels"]))
        self.assertFalse(self.convos.chatting)

    def test_two_contacts_sharing_a_prefix(self):
        self.radio.known[DANA + "11" * 26] = "Copy"
        self.radio.known[DANA + "22" * 26] = "Dana"
        del self.radio.known[DANA]
        self.assertIn("share that key", self.chat.send("dm" + DANA, "hi"))
        self.assertIn("share that key", self.chat.favorite("dm" + DANA, True))

    # --- favorites

    async def test_favorite_is_kept_on_the_radio(self):
        self.radio.details[full_key(SAM)]["flags"] = 0x02  # other bits are left as they are
        self.assertIsNone(self.chat.favorite("dm" + SAM, True))
        await self.settle()
        self.assertEqual(self.radio.flag_changes, [(full_key(SAM), 0x03)])
        self.assertTrue(next(c for c in self.chat.contacts() if c["name"] == "Sam")["favorite"])
        self.assertIn(f"[console] {SAM} Sam a favorite\n", self.out.getvalue())
        self.assertIsNone(self.chat.favorite("dm" + SAM, False))
        await self.settle()
        self.assertEqual(self.radio.flag_changes[-1], (full_key(SAM), 0x02))
        self.assertIn(f"[console] {SAM} Sam not a favorite\n", self.out.getvalue())

    async def test_a_repeater_can_be_a_favorite(self):
        self.assertIsNone(self.chat.favorite("dm" + RELAY, True))
        await self.settle()
        self.assertEqual(self.radio.flag_changes, [(full_key(RELAY), 0x01)])

    async def test_already_so_asks_nothing(self):
        self.chat.favorite("dm" + DANA, False)
        await self.settle()
        self.assertEqual(self.radio.flag_changes, [])

    async def test_favorite_shows_at_once_and_goes_back_if_refused(self):
        live = {"public_key": full_key(DANA), "type": 1, "flags": 0, "adv_name": "Dana"}
        self.radio.known.clear()
        self.radio.flags_result = event(EventType.ERROR, {"reason": "busy"})
        with mock.patch.object(type(self.radio), "contacts", {full_key(DANA): live}):
            self.chat.favorite("dm" + DANA, True)
            self.assertEqual(live["flags"], 0x01)  # the page shows it before the radio answers
            await self.settle()
            self.assertEqual(live["flags"], 0)
        self.assertIn(f"[console] {DANA} Dana a favorite: the radio refused it", self.out.getvalue())

    def test_favorite_needs_a_contact(self):
        for to, why in (("ch0", "Pick a contact."), ("dm" + "bb" * 6, "isn't on the radio any more")):
            with self.subTest(to=to):
                self.assertIn(why, self.chat.favorite(to, True))
        self.assertEqual(self.radio.flag_changes, [])



class RoomServerTest(unittest.IsolatedAsyncioTestCase):
    """Once logged in to a room server, its posts come as direct messages."""

    async def test_posts_are_kept_with_who_wrote_them_and_never_answered(self):
        from mesh_contingency.bot import listen_for_console

        room = "e1e1e1e1e1e1"
        radio = FakeMeshCore({DANA: "Dana", room: "Town Room"})
        radio.details = {full_key(room): {"type": 3}}
        link = MeshLink(radio)
        convos = Conversations(node_name="Node")
        answered = []

        class Commands:
            async def handle(self, prefix, sender, text):
                answered.append(text)

        listen_for_console(radio, convos, link)
        link.listen(Commands())
        await radio.dm(room, "help", txt_type=2, signature=DANA[:8])
        await radio.dm(room, "who wrote this?", txt_type=2, signature="99999999")
        self.assertEqual(answered, [])  # a post that looks like a command isn't run
        messages = convos.snapshot()["direct"][0]["messages"]
        self.assertEqual([(m["sender"], m["text"]) for m in messages],
                         [("Dana", "help"), ("99999999", "who wrote this?")])
        console = ConsoleChat(radio, link, convos)
        self.assertTrue(next(c for c in console.contacts() if c["key"] == room)["can_message"])


if __name__ == "__main__":
    unittest.main()
