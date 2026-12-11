import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mesh_commands import MeshLink
from mesh_commands.testing import FakeMeshCore, full_key
from meshcore import EventType

from mesh_contingency import basemap as basemap_module
from mesh_contingency.alerts import Channel, parse_channel
from mesh_contingency.basemap import Basemap, build
from mesh_contingency.checkins import REPLY_EVERY, CheckinChannel, Checkins, load_checkins, parse_position
from mesh_contingency.conversations import Conversations
from mesh_contingency.state import Store

DANA = "d0d0d0d0d0d0"
SAM = "5a5a5a5a5a5a"
SPOT = "32.35008, -99.77465"
COMMS = "#contingency-comms"


class ParsePositionTest(unittest.TestCase):
    def test_what_radios_send(self):
        for text, expected in (
                (SPOT, (32.35008, -99.77465)),
                ("32.35008,-99.77465", (32.35008, -99.77465)),
                ("32.35008 -99.77465", (32.35008, -99.77465)),
                ("32.35008N 99.77465W", (32.35008, -99.77465)),
                ("32.35008° N, 99.77465° W", (32.35008, -99.77465)),
                ("-33.86, 151.21", (-33.86, 151.21)),
                ("At the shelter 32.35008, -99.77465 all ok", (32.35008, -99.77465)),
                ("https://maps.google.com/?q=32.35008,-99.77465", (32.35008, -99.77465)),
                ("+32.35, +99.77", (32.35, 99.77))):
            with self.subTest(text=text):
                self.assertEqual(parse_position(text), expected)

    def test_not_a_position(self):
        for text in ("", "help", "wx 79601", "10, 20", "12:30, 14:45", "1.5, 2", "95.12, 20.11",
                     "32.35, -199.77", "0.00, 0.00", "v1.2.3.4, 5.6", "132.35008, -99.77465"):
            with self.subTest(text=text):
                self.assertIsNone(parse_position(text))


class LoadCheckinsTest(unittest.TestCase):
    def test_the_channel(self):
        self.assertIsNone(load_checkins({}))
        self.assertEqual(load_checkins({"checkins": {"channel": "contingency-comms"}}).name, "#contingency-comms")
        self.assertTrue(load_checkins({"checkins": {"channel": "Public"}}).public)

    def test_mistakes(self):
        for config in ({"checkins": {"channel": "two words"}}, {"checkins": {"channel": ""}},
                       {"checkins": {"chanel": "#x"}}, {"checkins": "#x"}):
            with self.subTest(config=config), self.assertRaisesRegex(SystemExit, r"\[checkins\]"):
                load_checkins(config)


class CheckinsTest(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.contacts = {full_key(DANA): {"public_key": full_key(DANA), "adv_name": "Dana"},
                         full_key(SAM): {"public_key": full_key(SAM), "adv_name": "Sam"},
                         "ab" * 32: {"public_key": "ab" * 32, "adv_name": "Sam"}}
        self.checkins = self.load()

    def load(self):
        return Checkins(Store(self.dir / "checkins.json"), lambda: self.contacts)

    def test_a_checkin(self):
        self.assertTrue(self.checkins.checkin("Dana", SPOT, COMMS, when=100))
        self.assertEqual(self.checkins.snapshot(), [{"id": f"k{DANA}/{COMMS}", "name": "Dana", "key": DANA,
                                                     "lat": 32.35008, "lon": -99.77465, "time": 100, "via": COMMS}])
        self.assertEqual(self.out.getvalue(), f"[check-in] {DANA} Dana on {COMMS}\n")  # never where
        self.assertEqual(self.load().snapshot(), self.checkins.snapshot())  # kept across a restart

    def test_a_team_checkin_is_kept_across_a_restart(self):
        self.checkins.checkin("Dana", SPOT, "team-comm", when=100, team="team-comm")
        self.checkins.checkin("Sam", "32.10, -99.10", COMMS, when=200)
        self.assertEqual({c["name"]: c.get("team", False) for c in self.load().snapshot()},
                         {"Dana": "team-comm", "Sam": False})

    def test_only_a_position_is_one(self):
        self.assertFalse(self.checkins.checkin("Dana", "net at 7", COMMS))
        self.assertFalse(self.checkins.checkin(None, SPOT, COMMS))
        self.assertEqual(self.checkins.snapshot(), [])
        self.assertFalse((self.dir / "checkins.json").exists())

    def test_the_latest_of_each_radio(self):
        self.checkins.checkin("Dana", SPOT, COMMS, when=100)
        self.checkins.checkin("Dana", "32.40, -99.80", COMMS, when=200)
        self.checkins.checkin("Walker", "32.10, -99.10", COMMS, when=150)
        self.assertEqual([(c["name"], c["lat"]) for c in self.checkins.snapshot()],
                         [("Dana", 32.4), ("Walker", 32.1)])

    def test_one_on_each_channel(self):
        self.checkins.checkin("Dana", SPOT, COMMS, when=100)
        self.checkins.checkin("Dana", SPOT, "team-comm", when=200, team="team-comm")
        self.checkins.checkin("Dana", SPOT, "team-2", when=300, team="team-2")
        self.assertEqual([(c["id"], c.get("team")) for c in self.load().snapshot()],
                         [(f"k{DANA}/team-2", "team-2"), (f"k{DANA}/team-comm", "team-comm"),
                          (f"k{DANA}/{COMMS}", None)])
        self.assertTrue(self.checkins.checkout("Dana", "team-comm"))  # out of that one only
        self.assertEqual([c["via"] for c in self.checkins.snapshot()], ["team-2", COMMS])

    def test_from_before_a_channel_each(self):
        (self.dir / "checkins.json").write_text(json.dumps({"radios": {
            "k" + DANA: {"name": "Dana", "key": DANA, "lat": 32.0, "lon": -99.0, "time": 100, "via": "team-comm",
                         "team": True},
            "nWalker": {"name": "Walker", "key": None, "lat": 32.0, "lon": -99.0, "time": 50, "via": COMMS}}}))
        self.assertEqual([c["id"] for c in self.load().snapshot()], [f"k{DANA}/team-comm", f"nWalker/{COMMS}"])
        self.assertIn(f"nWalker/{COMMS}", json.loads((self.dir / "checkins.json").read_text())["radios"])

    def test_known_by_key_when_one_contact_has_the_name(self):
        self.checkins.checkin("Dana", SPOT, COMMS, when=100)
        self.checkins.checkin("Sam", SPOT, COMMS, when=100)  # two contacts are called Sam
        self.assertEqual(sorted((c["id"], c["key"]) for c in self.checkins.snapshot()),
                         [(f"k{DANA}/{COMMS}", DANA), (f"nSam/{COMMS}", None)])
        self.assertIn(f"[check-in] {DANA} Dana on {COMMS}\n[check-in] Sam on {COMMS}\n", self.out.getvalue())

    def test_heard_by_name_then_by_key_is_one_radio(self):
        contacts = dict(self.contacts)
        self.contacts.clear()
        self.checkins.checkin("Dana", SPOT, COMMS, when=100)
        self.contacts.update(contacts)
        self.checkins.checkin("Dana", SPOT, COMMS, when=200)
        self.assertEqual([c["id"] for c in self.checkins.snapshot()], [f"k{DANA}/{COMMS}"])

    def test_cleared_one_at_a_time(self):
        self.checkins.checkin("Dana", SPOT, COMMS)
        self.checkins.checkin("Walker", SPOT, COMMS)
        self.assertIsNone(self.checkins.clear(f"k{DANA}/{COMMS}"))
        self.assertEqual([c["id"] for c in self.load().snapshot()], [f"nWalker/{COMMS}"])
        self.assertEqual(self.checkins.clear(f"k{DANA}/{COMMS}"), "That check-in was already cleared.")
        self.assertIn("[console] cleared the check-in of Dana\n", self.out.getvalue())

    def test_checkout(self):
        self.checkins.checkin("Dana", SPOT, COMMS)
        self.checkins.checkin("Walker", SPOT, COMMS)
        self.assertFalse(self.checkins.checkout("Dana", "team-comm"))  # not checked in there
        self.assertTrue(self.checkins.checkout("Dana", COMMS))
        self.assertEqual([c["id"] for c in self.load().snapshot()], [f"nWalker/{COMMS}"])
        self.assertFalse(self.checkins.checkout("Dana", COMMS))
        self.assertTrue(self.checkins.checkout("Walker", COMMS))  # known by name only
        self.assertEqual(self.checkins.snapshot(), [])
        self.assertIn(f"[check-in] {DANA} Dana checked out of {COMMS}\n[check-in] Walker checked out of {COMMS}\n",
                      self.out.getvalue())

    def test_where_in_words(self):
        places = []
        checkins = Checkins(Store(self.dir / "checkins.json"), lambda: self.contacts,
                            lambda lat, lon: places[0] if places else None)
        checkins.checkin("Dana", SPOT, COMMS)
        self.assertNotIn("near", checkins.snapshot()[0])  # the map isn't ready
        places.append("White Bl & Nobles Ranch Rd")
        self.assertEqual(checkins.snapshot()[0]["near"], "White Bl & Nobles Ranch Rd")
        self.assertEqual(self.load().snapshot()[0]["near"], "White Bl & Nobles Ranch Rd")  # kept
        checkins.checkin("Walker", SPOT, COMMS)
        self.assertEqual(checkins.snapshot()[0]["near"], "White Bl & Nobles Ranch Rd")
        self.assertNotIn("Nobles", self.out.getvalue())  # never in the log

    def test_a_damaged_file(self):
        (self.dir / "checkins.json").write_text('{"radios": []}')
        self.assertEqual(self.load().snapshot(), [])


class CheckinChannelTest(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.checkins = Checkins(Store())
        self.clock = [1000.0]
        self.channel = CheckinChannel(self.checkins, parse_channel(COMMS), 4, clock=lambda: self.clock[0])

    def test_in_and_out(self):
        self.assertEqual(self.channel.heard(4, "Dana", SPOT), "@[Dana] checked in")
        self.assertEqual([c["name"] for c in self.checkins.snapshot()], ["Dana"])
        self.assertEqual(self.channel.heard(4, "Dana", " Checkout. "), "@[Dana] checked out")
        self.assertEqual(self.checkins.snapshot(), [])
        self.assertEqual(self.channel.heard(4, "Dana", "check out"), "@[Dana] you were not checked in")

    def test_only_on_its_channel(self):
        self.assertIsNone(self.channel.heard(0, "Dana", SPOT))
        self.assertIsNone(self.channel.heard(0, "Dana", "checkout"))
        self.assertIsNone(self.channel.heard(4, "Dana", "net at 7"))
        self.assertIsNone(self.channel.heard(4, "Dana", "checkout at 5"))
        self.assertIsNone(self.channel.heard(4, None, SPOT))
        self.assertEqual(self.checkins.snapshot(), [])

    def test_answered_once_in_a_while(self):
        self.assertTrue(self.channel.heard(4, "Dana", SPOT))
        self.clock[0] += REPLY_EVERY - 1
        self.assertIsNone(self.channel.heard(4, "Dana", "32.40, -99.80"))
        self.assertEqual(self.checkins.snapshot()[0]["lat"], 32.4)  # still moved
        self.clock[0] += 1
        self.assertTrue(self.channel.heard(4, "Dana", SPOT))

    def test_answered_again_after_a_checkout(self):
        self.channel.heard(4, "Dana", SPOT)
        self.channel.heard(4, "Dana", "checkout")
        self.assertEqual(self.channel.heard(4, "Dana", SPOT), "@[Dana] checked in")


class HeardTest(unittest.IsolatedAsyncioTestCase):
    """What the radio hears on the check-in channel is answered there, and
    a position anywhere else isn't a check-in."""

    async def test_on_the_checkin_channel_only(self):
        from mesh_contingency.bot import listen_for_console

        out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        radio = FakeMeshCore({DANA: "Dana"})
        convos = Conversations(node_name="Node")
        convos.channel_names = {0: "Public", 4: COMMS}
        checkins = Checkins(Store(), lambda: radio.contacts)
        link = MeshLink(radio)
        listen_for_console(radio, convos, link, CheckinChannel(checkins, parse_channel(COMMS), 4))
        await radio.dm(DANA, SPOT)
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 0, "text": "Sam: 32.10, -99.10"})
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 4, "text": "Walker: 32.10, -99.10"})
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 4, "text": "Walker: net at 7"})
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertEqual([(c["name"], c["via"]) for c in checkins.snapshot()], [("Walker", COMMS)])
        self.assertIn(f"[check-in] Walker on {COMMS}", out.getvalue())
        self.assertEqual(radio.channel_sent, [(4, "@[Walker] checked in")])

    async def test_on_the_team_channel_too(self):
        from mesh_contingency.bot import listen_for_console

        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        radio = FakeMeshCore({DANA: "Dana"})
        convos = Conversations(node_name="Node")
        convos.channel_names = {0: "Public", 4: COMMS, 5: "team-comm"}
        checkins = Checkins(Store(), lambda: radio.contacts)
        team = Channel("team-comm", bytes.fromhex("5a" * 16))
        recorded = []
        team_log = SimpleNamespace(sent=lambda slot, text, ok: slot == 5 and not recorded.append((text, ok)))
        listen_for_console(radio, convos, MeshLink(radio), CheckinChannel(checkins, parse_channel(COMMS), 4),
                           [CheckinChannel(checkins, team, 5, team="team-comm")], team_log)
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 4, "text": "Walker: 32.10, -99.10"})
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 5, "text": "Dana: 32.20, -99.20"})
        for _ in range(5):
            await asyncio.sleep(0)
        rows = {c["name"]: (c["via"], c.get("team", False)) for c in checkins.snapshot()}
        self.assertEqual(rows, {"Walker": (COMMS, False), "Dana": ("team-comm", "team-comm")})
        self.assertEqual(radio.channel_sent, [(4, "@[Walker] checked in"), (5, "@[Dana] checked in")])
        self.assertEqual(recorded, [("@[Dana] checked in", True)])  # the team channel's answer is recorded
        await radio.deliver(EventType.CHANNEL_MSG_RECV, {"channel_idx": 4, "text": "Dana: 32.30, -99.30"})
        self.assertEqual(sorted((c["via"], c.get("team")) for c in checkins.snapshot() if c["name"] == "Dana"),
                         [(COMMS, None), ("team-comm", "team-comm")])  # a pin for each


def tiger(url, params):
    """TIGERweb's answers for two counties, a town in one, a town outside both and a road."""
    square = [[-100.0, 32.0], [-99.5, 32.0], [-99.5, 32.5], [-100.0, 32.5], [-100.0, 32.0]]
    if url == basemap_module.COUNTIES:
        assert params["where"].startswith("STATE='48' AND BASENAME IN ('Taylor','Jones'"), params["where"]
        return {"features": [{"properties": {"BASENAME": "Taylor"},
                              "geometry": {"type": "Polygon", "coordinates": [square]}},
                             {"properties": {"BASENAME": "Jones"}, "geometry": {"type": "MultiPolygon", "coordinates": [
                                 [[[x, y + 0.5] for x, y in square]]]}}]}
    if url == basemap_module.PLACES[0]:  # two pages
        features = [{"attributes": {"NAME": "Abilene city", "INTPTLAT": "+32.25", "INTPTLON": "-99.75",
                                    "AREALAND": 9}},
                    {"attributes": {"NAME": "Far town", "INTPTLAT": "+31.0", "INTPTLON": "-99.75", "AREALAND": 99}}]
    elif url == basemap_module.PLACES[1]:
        features = [{"attributes": {"NAME": "Potosi CDP", "INTPTLAT": "32.3", "INTPTLON": "-99.6", "AREALAND": 20}}]
    elif url in basemap_module.ROADS:
        features = [{"properties": {"NAME": "I- 20"}, "geometry": {"type": "LineString", "coordinates": [
                        [-100.123456, 32.1], [-99.6, 32.2]]}},
                    {"properties": {}, "geometry": None}]
    elif url == basemap_module.STREETS:
        assert params["where"] == "MTFCC IN ('S1400','S1630')", params["where"]
        features = [{"properties": {"NAME": "Main St"},
                     "geometry": {"type": "LineString", "coordinates": [[-99.8, 32.2], [-99.7, 32.2]]}},
                    {"properties": {"NAME": None},
                     "geometry": {"type": "LineString", "coordinates": [[-99.8, 32.3], [-99.7, 32.3]]}},
                    {"geometry": {"type": "MultiLineString", "coordinates": [[[-101.0, 32.2], [-99.7, 32.2]]]}}]
    else:
        raise AssertionError(url)
    if params.get("returnCountOnly"):
        return {"count": len(features)}
    return {"features": features[params["resultOffset"]:params["resultOffset"] + params["resultRecordCount"]]}


class BasemapTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_build(self):
        with mock.patch.object(basemap_module, "_get", tiger):
            data = build(["Taylor, TX", "Jones, TX"])
        self.assertEqual([o["name"] for o in data["outlines"]], ["Taylor", "Jones"])
        self.assertEqual(data["bbox"], [-100.0, 32.0, -99.5, 33.0])
        self.assertEqual([(t["name"], t["lat"]) for t in data["towns"]], [("Potosi", 32.3), ("Abilene", 32.25)])
        self.assertEqual([(r["name"], r["primary"], r["lines"]) for r in data["roads"]],
                         [("I- 20", True, [[[-100.1235, 32.1], [-99.6, 32.2]]]),
                          ("I- 20", False, [[[-100.1235, 32.1], [-99.6, 32.2]]])])

    def test_streets_in_the_counties_only(self):
        with mock.patch.object(basemap_module, "_get", tiger):
            data = build(["Taylor, TX", "Jones, TX"])
        self.assertEqual(data["streets"], [[[-99.8, 32.2], [-99.7, 32.2]], [[-99.8, 32.3], [-99.7, 32.3]]])
        self.assertEqual((data["street_names"], data["names"]), ([0, -1], ["Main St"]))
        self.assertEqual(data["version"], basemap_module.VERSION)

    async def test_streets_in_words_once_built(self):
        with mock.patch.object(basemap_module, "_get", tiger):
            data = build(["Taylor, TX", "Jones, TX"])
        basemap = Basemap(self.dir, ["Taylor, TX", "Jones, TX"], lambda counties: data)
        self.assertIsNone(basemap.near(32.2, -99.75))
        await basemap.run()
        self.assertEqual(basemap.near(32.2, -99.75), "Main St")
        again = Basemap(self.dir, ["Taylor, TX", "Jones, TX"], self.fail)  # read from basemap.json
        await again.run()
        self.assertEqual(again.near(32.2005, -99.75), "Main St")

    def test_pages(self):
        with mock.patch.object(basemap_module, "_get", tiger), mock.patch.object(basemap_module, "PAGE", 1):
            data = build(["Taylor, TX", "Jones, TX"])
        self.assertEqual([t["name"] for t in data["towns"]], ["Potosi", "Abilene"])

    def test_a_page_missing(self):
        def short(url, params):
            answer = tiger(url, params)
            return {"features": []} if url == basemap_module.STREETS and "resultOffset" in params else answer

        with mock.patch.object(basemap_module, "_get", short), self.assertRaisesRegex(ValueError, "gave 0 of 3"):
            build(["Taylor, TX", "Jones, TX"])

    def test_a_county_tigerweb_doesnt_know(self):
        with mock.patch.object(basemap_module, "_get", tiger), self.assertRaisesRegex(ValueError, "Nolan, TX"):
            build(["Taylor, TX", "Jones, TX", "Nolan, TX"])

    async def test_built_once_and_kept(self):
        built = []

        def builder(counties):
            built.append(counties)
            return {"version": basemap_module.VERSION, "counties": counties, "built": 5, "towns": [], "roads": [],
                    "streets": [[[0, 0], [1, 1]]]}

        basemap = Basemap(self.dir, ["Taylor, TX"], builder)
        self.assertEqual(basemap.status()["ready"], False)
        await basemap.run()
        self.assertEqual(json.loads(basemap.body)["built"], 5)
        self.assertEqual(json.loads((self.dir / "basemap.json").read_text())["counties"], ["Taylor, TX"])
        self.assertEqual((self.dir / "basemap.json").stat().st_mode & 0o777, 0o600)
        await Basemap(self.dir, ["Taylor, TX"], builder).run()  # after a restart: not built again
        self.assertEqual(len(built), 1)
        other = Basemap(self.dir, ["Taylor, TX", "Jones, TX"], builder)
        self.assertTrue(other.status()["ready"])  # the old map shows until the new one is ready
        await other.run()
        self.assertEqual(built[-1], ["Taylor, TX", "Jones, TX"])
        self.assertIn("Map: built for 2 counties (0 towns, 0 highways, 1 streets)", self.out.getvalue())

    async def test_an_older_map_is_built_again(self):
        (self.dir / "basemap.json").write_text(json.dumps({"counties": ["Taylor, TX"], "built": 1}))
        basemap = Basemap(self.dir, ["Taylor, TX"], lambda counties: {"version": basemap_module.VERSION,
                                                                      "counties": counties, "built": 2, "towns": [],
                                                                      "roads": []})
        self.assertTrue(basemap.status()["ready"])
        await basemap.run()
        self.assertEqual(basemap.status()["built"], 2)

    async def test_tried_again_until_it_works(self):
        answers = [OSError("no network"), {"version": basemap_module.VERSION, "counties": ["Taylor, TX"], "built": 5,
                                           "towns": [], "roads": []}]

        def builder(counties):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        basemap = Basemap(None, ["Taylor, TX"], builder)
        waits = []

        async def sleep(seconds):
            waits.append(seconds)
            self.assertEqual(basemap.status()["problem"], "no network")

        with mock.patch.object(basemap_module.asyncio, "sleep", sleep):
            await basemap.run()
        self.assertEqual(waits, [basemap_module.RETRY_SECONDS])
        self.assertEqual(basemap.status()["problem"], None)
        self.assertIn("Map: couldn't build it (no network); trying again every 10 min", self.out.getvalue())

    async def test_no_counties_no_map(self):
        basemap = Basemap(self.dir, [], lambda counties: self.fail("built"))
        await basemap.run()
        self.assertIsNone(basemap.body)


if __name__ == "__main__":
    unittest.main()


class OpenCheckinChannelTest(unittest.IsolatedAsyncioTestCase):
    async def test_found_or_added_on_the_radio(self):
        from mesh_contingency.bot import open_checkin_channel

        out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        radio = FakeMeshCore()
        checkins = Checkins(Store())
        self.assertIsNone(await open_checkin_channel(radio, checkins, None))
        self.assertIn("No check-ins: set [checkins] channel", out.getvalue())
        channel = await open_checkin_channel(radio, checkins, parse_channel(COMMS))
        self.assertEqual(radio.channels[channel.slot][0], COMMS)
        self.assertIn(f"Check-ins on the {COMMS} channel (slot {channel.slot}).", out.getvalue())
        self.assertEqual((await open_checkin_channel(radio, checkins, parse_channel(COMMS))).slot, channel.slot)
