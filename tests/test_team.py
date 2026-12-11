import contextlib
import datetime
import io
import stat
import tempfile
import unittest
from pathlib import Path

from mesh_commands.testing import FakeMeshCore
from meshcore import EventType

from mesh_contingency.alerts import PUBLIC_SECRET, hashtag_secret
from mesh_contingency.bot import join_team, record_team_channels
from mesh_contingency.conversations import Conversations
from mesh_contingency.state import State
from mesh_contingency.team import COLORS, TeamLog, load_teams, record_team

KEY = "5a" * 16


def teams(*entries):
    return {"teams": [dict(entry) for entry in entries]}


class LoadTeamsTest(unittest.TestCase):
    def test_none_without_them(self):
        self.assertEqual(load_teams({}), [])
        self.assertEqual(load_teams({"teams": []}), [])

    def test_a_list_of_private_channels(self):
        found = load_teams(teams({"channel": " team-comm ", "key": KEY.upper(), "color": "Yellow"},
                                 {"channel": "team-2", "key": "6b" * 16, "color": "#A0B1C2"},
                                 {"channel": "team-3", "key": "7c" * 16}))
        self.assertEqual([(t.name, t.channel.secret.hex(), t.color) for t in found],
                         [("team-comm", KEY, COLORS["yellow"]), ("team-2", "6b" * 16, "#a0b1c2"),
                          ("team-3", "7c" * 16, COLORS["green"])])

    def test_the_old_single_team(self):
        with self.assertRaises(SystemExit) as caught:
            load_teams({"team": {"channel": "t", "key": KEY}})
        self.assertIn("[team] is now [[teams]]", str(caught.exception))

    def test_mistakes(self):
        for section, says in [({"channel": "t"}, "needs channel"), ({"key": KEY}, "needs channel"),
                              ({"channel": "t", "key": KEY, "slot": 2}, "may only set"),
                              ({"channel": "", "key": KEY}, "1 to 31 bytes"),
                              ({"channel": "x" * 32, "key": KEY}, "1 to 31 bytes"),
                              ({"channel": "t", "key": "abc"}, "32 hex digits"),
                              ({"channel": "t", "key": "zz" * 16}, "32 hex digits"),
                              ({"channel": "t", "key": 5}, "32 hex digits"),
                              ({"channel": "t", "key": "00" * 16}, "private key"),
                              ({"channel": "t", "key": PUBLIC_SECRET.hex()}, "private key"),
                              ({"channel": "#t", "key": hashtag_secret("#t").hex()}, "private key"),
                              ({"channel": "t", "key": KEY, "color": "mauve"}, "color is one of"),
                              ({"channel": "t", "key": KEY, "color": "#abc"}, "color is one of")]:
            with self.subTest(section=section), self.assertRaises(SystemExit) as caught:
                load_teams(teams(section))
            self.assertIn(says, str(caught.exception))
            self.assertIn("[[teams]] 1", str(caught.exception))

    def test_a_channel_twice(self):
        for second in ({"channel": "t", "key": "6b" * 16}, {"channel": "u", "key": KEY}):
            with self.subTest(second=second), self.assertRaises(SystemExit) as caught:
                load_teams(teams({"channel": "t", "key": KEY}, second))
            self.assertIn("twice", str(caught.exception))


class JoinTeamTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.radio = FakeMeshCore({})
        self.team = load_teams(teams({"channel": "team-comm", "key": KEY}))[0].channel

    async def test_added_once(self):
        await join_team(self.radio, self.team)
        slot = next(i for i, (_, key) in enumerate(self.radio.channels) if key == self.team.secret)
        self.assertEqual(self.radio.channels[slot][0], "team-comm")
        await join_team(self.radio, self.team)
        self.assertEqual(sum(key == self.team.secret for _, key in self.radio.channels), 1)
        self.assertIn(f"Team channel team-comm (slot {slot})", self.out.getvalue())
        self.assertNotIn(KEY, self.out.getvalue())

    async def test_no_room(self):
        self.radio.channels = [("Public", PUBLIC_SECRET)] + [(f"c{i}", bytes([i]) * 16) for i in range(1, 8)]
        await join_team(self.radio, self.team)
        self.assertIn("No free channel slot on the radio for team-comm", self.out.getvalue())


class TeamLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data"
        self.now = 1765487040.0
        found = load_teams(teams({"channel": "team-comm", "key": KEY}, {"channel": "team-2", "key": "6b" * 16}))
        self.team, self.team2 = (t.channel for t in found)

    def log(self, **kw):
        return TeamLog(self.dir, {4: self.team, 6: self.team2}, "Node", clock=lambda: self.now, **kw)

    def test_records_what_is_said(self):
        log = self.log()
        self.assertTrue(log.heard({"channel_idx": 4, "text": "Dana: Net at 7\tsharp\nok", "sender_timestamp": 99,
                                   "path_len": 2, "SNR": 7.5}))
        self.assertFalse(log.heard({"channel_idx": 1, "text": "Eve: elsewhere"}))
        self.assertTrue(log.heard({"channel_idx": 6, "text": "Ray: on two"}))
        self.assertTrue(log.sent(4, "Copy", ok=True))
        self.assertTrue(log.sent(6, "Lost", ok=False))
        self.assertFalse(log.sent(0, "Public"))
        (path,) = log.files()
        self.assertEqual(path.name, f"team_{datetime.datetime.fromtimestamp(self.now):%Y%m%d-%H%M%S}.txt")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.dir.stat().st_mode), 0o700)
        lines = path.read_text().splitlines()
        self.assertTrue(lines[0].startswith("# time\tfrom\tto"))
        self.assertEqual([line.split("\t")[1:] for line in lines[1:]], [
            ["Dana", "team-comm", "heard", "99", "2", "7.5", "Net at 7 sharp ok"],
            ["Ray", "team-2", "heard", "-", "-", "-", "on two"],
            ["Node", "team-comm", "sent", "-", "-", "-", "Copy"],
            ["Node", "team-2", "failed", "-", "-", "-", "Lost"]])
        for unwanted in ("Eve", "Public", KEY):
            self.assertNotIn(unwanted, path.read_text())

    def test_a_restart_carries_on_and_reads_back_each_channel(self):
        self.log().heard({"channel_idx": 4, "text": "Dana: one", "path_len": 255})
        self.now += 3600
        log = self.log()
        log.sent(4, "two")
        log.heard({"channel_idx": 6, "text": "Ray: other"})
        self.assertEqual(len(log.files()), 1)
        self.assertEqual([(e["sender"], e["text"], e["own"], e["hops"], e["status"]) for e in log.recent(4, 200)],
                         [("Dana", "one", False, 0, None), ("Node", "two", True, None, "sent")])
        self.assertEqual(log.recent(4, 200)[1]["time"], self.now)
        self.assertEqual([e["text"] for e in log.recent(6, 200)], ["other"])
        self.assertEqual(log.recent(1, 200), [])

    def test_a_new_file_past_the_limit(self):
        log = self.log(max_file=400)
        for i in range(10):
            log.heard({"channel_idx": 4, "text": f"Dana: message {i} " + "x" * 40})
            self.now += 1
        files = log.files()
        self.assertGreater(len(files), 1)
        self.assertTrue(all(f.stat().st_size <= 400 for f in files))
        self.assertEqual([e["text"].split()[1] for e in log.recent(4, 200)], [str(i) for i in range(10)])
        self.assertEqual([e["text"].split()[1] for e in log.recent(4, 3)], ["7", "8", "9"])

    def test_two_files_in_one_second_stay_in_order(self):
        log = self.log(max_file=120)
        for i in range(3):
            log.heard({"channel_idx": 4, "text": f"Dana: {i} " + "y" * 30})
        self.assertEqual([e["text"][0] for e in log.recent(4, 200)], ["0", "1", "2"])

    def test_a_disk_that_refuses(self):
        log = self.log()
        self.dir.chmod(0o500)
        self.addCleanup(self.dir.chmod, 0o700)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertFalse(record_team(log.heard, {"channel_idx": 4, "text": "Dana: hi"}))
        self.assertIn("couldn't record a team channel message", out.getvalue())


class RestartTest(unittest.IsolatedAsyncioTestCase):
    """The bot's side: the record fills each team channel's conversation back
    in, and what the radio kept while the bot was down is recorded after it."""

    async def asyncSetUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.state = State(self.enterContext(tempfile.TemporaryDirectory()))
        self.teams = load_teams(teams({"channel": "team-comm", "key": KEY}, {"channel": "team-2", "key": "6b" * 16}))

    async def start(self, radio):
        convos = Conversations(node_name="Node")
        log = await record_team_channels(radio, self.teams, self.state, convos)
        return convos, log

    async def test_nothing_lost_over_a_restart(self):
        radio = FakeMeshCore({})
        convos, log = await self.start(radio)
        slots = {channel.name: slot for slot, channel in log.channels.items()}
        self.assertEqual(len(slots), 2)
        one, two = slots["team-comm"], slots["team-2"]
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": one, "text": "Dana: before"})
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": two, "text": "Ray: on two"})
        log.sent(one, "from the console")

        radio = FakeMeshCore({})  # the bot restarts; the radio kept a message meanwhile
        for team in self.teams:
            radio.channels[slots[team.name]] = (team.name, team.channel.secret)
        convos, log = await self.start(radio)
        by_slot = {c["slot"]: [m["text"] for m in c["messages"]] for c in convos.snapshot()["channels"]}
        self.assertEqual(by_slot[one], ["before", "from the console"])
        self.assertEqual(by_slot[two], ["on two"])
        self.assertIn("3 message(s) put back in the console", self.out.getvalue())
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": one, "text": "Ray: while down"})
        self.assertEqual([e["text"] for e in log.recent(one, 200)], ["before", "from the console", "while down"])

    async def test_no_team_channels(self):
        self.teams = []
        self.assertIsNone((await self.start(FakeMeshCore({})))[1])
