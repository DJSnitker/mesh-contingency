import unittest

from mesh_contingency.conversations import Conversations, split_sender

KEY = "ab" * 32


class SplitSenderTest(unittest.TestCase):
    def test_name_and_message(self):
        self.assertEqual(split_sender("Dana: hello: there"), ("Dana", "hello: there"))

    def test_no_name(self):
        self.assertEqual(split_sender("hello"), (None, "hello"))
        self.assertEqual(split_sender(" : hello"), (None, " : hello"))


class ConversationsTest(unittest.TestCase):
    def setUp(self):
        self.convos = Conversations(keep=3, node_name="Node")
        self.convos.channel_names = {0: "Public", 3: "#wx-test"}

    def test_channels_in_slot_order_with_their_messages(self):
        self.convos.channel_heard({"channel_idx": 3, "text": "Dana: hi", "path_len": 255, "SNR": 7.5}, when=10)
        self.convos.channel_sent(3, "TEST: a test", when=11)
        self.convos.channel_heard({"channel_idx": 5, "text": "Sam: who's here", "path_len": 2}, when=12)
        self.convos.channel_heard({"text": "no slot"})  # ignored
        snap = self.convos.snapshot()
        self.assertEqual(snap["node"], "Node")
        self.assertEqual([(c["id"], c["slot"], c["name"]) for c in snap["channels"]],
                         [("ch0", 0, "Public"), ("ch3", 3, "#wx-test"), ("ch5", 5, "slot 5")])
        self.assertEqual(snap["channels"][0]["messages"], [])
        self.assertEqual(snap["channels"][1]["messages"], [
            {"time": 10, "sender": "Dana", "text": "hi", "own": False, "hops": 0, "snr": 7.5, "status": None},
            {"time": 11, "sender": "Node", "text": "TEST: a test", "own": True, "hops": None, "snr": None,
             "status": "sent"}])
        self.assertEqual(snap["channels"][2]["messages"][0]["hops"], 2)

    def test_keeps_the_newest(self):
        for i in range(5):
            self.convos.channel_heard({"channel_idx": 0, "text": f"Dana: {i}"}, when=i)
        self.assertEqual([m["text"] for m in self.convos.snapshot()["channels"][0]["messages"]], ["2", "3", "4"])

    def test_direct_messages_by_contact_newest_first(self):
        self.convos.direct_heard({"pubkey_prefix": KEY[:12], "text": "wx 79601", "path_len": 1}, "Dana", when=10)
        self.convos.direct_sent(KEY, "79601 Clear", "Dana", when=11)
        self.convos.direct_heard({"pubkey_prefix": "cd" * 6, "text": "help"}, None, when=20)
        self.convos.direct_heard({"text": "no key"})  # ignored
        self.convos.direct_heard({"pubkey_prefix": KEY[:12], "text": "OK", "txt_type": 1})  # a command-line reply
        direct = self.convos.snapshot()["direct"]
        self.assertEqual([(c["id"], c["key"], c["name"]) for c in direct],
                         [("dm" + "cd" * 6, "cd" * 6, "cd" * 6), ("dm" + KEY[:12], KEY[:12], "Dana")])
        self.assertEqual([(m["sender"], m["text"], m["own"]) for m in direct[1]["messages"]],
                         [("Dana", "wx 79601", False), ("Node", "79601 Clear", True)])

    def test_room_posts_name_who_wrote_them(self):
        self.convos.direct_heard({"pubkey_prefix": "ee" * 6, "text": "net at 8", "txt_type": 2,
                                  "signature": "d0d0d0d0"}, "Town Room", when=5, author="Dana")
        room = self.convos.snapshot()["direct"][0]
        self.assertEqual((room["name"], room["messages"][0]["sender"]), ("Town Room", "Dana"))

    def test_sent_messages_carry_their_status(self):
        entry = self.convos.direct_sent(KEY, "hello", "Dana", when=1)
        self.assertEqual(entry["status"], "sending")
        entry["status"] = "delivered"
        failed = self.convos.channel_sent(0, "hi all", when=2, status="sending")
        failed["status"] = "failed"
        snap = self.convos.snapshot()
        self.assertEqual(snap["direct"][0]["messages"][0]["status"], "delivered")
        self.assertEqual(snap["channels"][0]["messages"][0]["status"], "failed")

    def test_chatting(self):
        self.assertFalse(self.convos.is_chatting(KEY[:12]))
        self.convos.chat_with(KEY.upper())
        self.assertTrue(self.convos.is_chatting(KEY[:12]))
        self.assertFalse(self.convos.is_chatting("cd" * 6))

    def test_a_contact_named_later_keeps_the_name(self):
        self.convos.direct_heard({"pubkey_prefix": KEY[:12], "text": "hi"}, None, when=1)
        self.convos.direct_sent(KEY, "hello", "Dana", when=2)
        self.convos.direct_sent(KEY, "again", None, when=3)
        self.assertEqual(self.convos.snapshot()["direct"][0]["name"], "Dana")


if __name__ == "__main__":
    unittest.main()
