import asyncio
import contextlib
import io
import unittest

from mesh_commands import MeshLink
from mesh_commands.testing import FakeCommands, FakeMeshCore, event, full_key
from meshcore import EventType

from mesh_contingency import radio_control
from mesh_contingency.actions import ConsoleActions
from mesh_contingency.alerts import PUBLIC_SECRET, Channel, hashtag_secret
from mesh_contingency.chat import ConsoleChat
from mesh_contingency.conversations import Conversations
from mesh_contingency.radio_control import RadioControl, parse_radio, telemetry_lines
from mesh_contingency.team import Team

DANA = "d0d0d0d0d0d0"
HILL = "a1a1a1a1a1a1"
RIDGE = "b2b2b2b2b2b2"
WX = Channel("#wx-test", hashtag_secret("#wx-test"))


class MoreCommands(FakeCommands):
    """The radio requests the console adds, answered as a test sets them."""

    async def share_contact(self, key):
        self.radio.calls.append(("share", key))
        return event(EventType.OK)

    async def export_contact(self, key=None):
        self.radio.calls.append(("export", key))
        return event(EventType.CONTACT_URI, {"uri": "meshcore://" + ("ab" if key else "cd")})

    async def import_contact(self, card):
        self.radio.calls.append(("import", card))
        return self.radio.import_result

    async def send_path_discovery_sync(self, contact):
        return self.radio.path_answer

    async def send_trace(self, tag=None, path=None, **_):
        self.radio.calls.append(("trace", path))
        self.radio.trace_tag = tag
        return event(EventType.MSG_SENT, {"suggested_timeout": 4000})

    async def send_login_sync(self, contact, password):
        self.radio.calls.append(("login", contact["public_key"], password))
        return self.radio.login_answer

    async def send_logout(self, key):
        return event(EventType.OK)

    async def req_status_sync(self, contact):
        return self.radio.status_answer

    async def req_telemetry_sync(self, contact):
        return [{"channel": 1, "type": "voltage", "value": 4.05}]

    async def req_neighbours_sync(self, contact):
        return {"neighbours": [{"pubkey": RIDGE[:8], "secs_ago": 300, "snr": 7.5}]}

    async def req_acl_sync(self, contact):
        return [{"key": DANA, "perm": 3}, {"key": "eeeeeeeeeeee", "perm": 0}]

    async def set_advert_loc_policy(self, policy):
        return await self._set("set_advert_loc_policy", policy, adv_loc_policy=policy)

    async def get_stats_radio(self):
        return event(EventType.STATS_RADIO, {"noise_floor": -110, "last_rssi": -80, "last_snr": 9.25,
                                             "tx_air_secs": 600, "rx_air_secs": 3600})

    async def send_cmd(self, contact, command):
        self.radio.calls.append(("cmd", contact["public_key"], command))
        return event(EventType.MSG_SENT, {})

    async def send_node_discover_req(self, kinds, prefix_only=True):
        self.radio.calls.append(("discover", kinds, prefix_only))
        return event(EventType.MSG_SENT, {"tag": 0x01020304})

    async def get_autoadd_config(self):
        return self.radio.autoadd_answer

    async def set_autoadd_config(self, flags):
        self.radio.autoadd_answer = event(EventType.AUTOADD_CONFIG, {"config": flags})
        return event(EventType.OK)

    async def set_other_params_from_infos(self, infos):
        return await self._set("set_other_params", **{k: v for k, v in infos.items() if k.startswith("telemetry")})

    async def get_stats_packets(self):
        return event(EventType.STATS_PACKETS, {"recv": 10, "sent": 4, "flood_tx": 3, "direct_tx": 1,
                                               "flood_rx": 8, "direct_rx": 2, "recv_errors": None})


class Radio(FakeMeshCore):
    def __init__(self):
        super().__init__({DANA: "Dana", HILL: "Hilltop", RIDGE: "Ridge"})
        self.commands = MoreCommands(self)
        self.details = {full_key(HILL): {"type": 2}, full_key(RIDGE): {"type": 2},
                        full_key(DANA): {"out_path_len": 2, "out_path": "a1b2", "out_path_hash_mode": 0}}
        self.channels[3] = ("#wx-test", hashtag_secret("#wx-test"))
        self.calls = []
        self.pending_contacts = {}
        self.import_result = event(EventType.OK)
        self.path_answer = event(EventType.PATH_RESPONSE, {"out_path": "a1b2", "out_path_hash_len": 1,
                                                           "in_path": "", "in_path_hash_len": 1})
        self.login_answer = event(EventType.LOGIN_SUCCESS, {"is_admin": True})
        self.status_answer = {"uptime": 7200, "bat": 4100, "nb_recv": 5, "nb_sent": 2, "last_snr": 6.0}
        self.trace_tag = None
        self.self_info.update(telemetry_mode_base=2, telemetry_mode_loc=0, telemetry_mode_env=1)
        self.autoadd_answer = event(EventType.AUTOADD_CONFIG, {"config": 0x04})
        self.cli_reply = event(EventType.CONTACT_MSG_RECV, {"text": "> 22\nOK"})
        self.discovered = []

    def pop_pending_contact(self, key):
        return self.pending_contacts.pop(key, None)

    async def wait_for_event(self, event_type, filters=None, timeout=None):
        if event_type == EventType.CONTACT_MSG_RECV and filters == {"pubkey_prefix": HILL, "txt_type": 1}:
            return self.cli_reply
        if event_type == EventType.DISCOVER_RESPONSE and filters == {"tag": "04030201"}:
            return event(event_type, self.discovered.pop(0)) if self.discovered else None
        if event_type == EventType.TRACE_DATA and filters == {"tag": self.trace_tag}:
            return event(EventType.TRACE_DATA, {"path": [{"hash": "a1", "snr": 8.0}, {"hash": "b2", "snr": 5.5},
                                                         {"snr": 4.25}]})
        return None


class RadioControlTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.radio = Radio()
        self.link = MeshLink(self.radio)
        self.convos = Conversations(node_name="test-node")
        self.jobs = ConsoleActions({}, self.link)
        chat = ConsoleChat(self.radio, self.link, self.convos)
        self.control = RadioControl(self.radio, chat, self.jobs, self.convos, WX, admins={full_key(DANA)})
        await self.control.start()

    async def run_it(self, action, **params):
        """Do action; the run's (status, messages), or why it didn't start."""
        why = self.control.do(action, params)
        if why:
            return why
        while self.link._background:
            await asyncio.gather(*self.link._background)
        run = self.jobs.snapshot()["runs"][0]
        return run["status"], run["messages"]

    async def test_snapshot(self):
        snap = self.control.snapshot()
        self.assertEqual((snap["name"], snap["freq"], snap["preset"], snap["model"], snap["firmware"]),
                         ("test-node", 910.525, "Canada / USA", "Test Board", "v1.9"))
        self.assertEqual([(c["slot"], c["name"], c["public"], c["alert"]) for c in snap["channels"]],
                         [(0, "Public", True, False), (3, "#wx-test", False, True)])
        self.assertEqual(snap["max_channels"], 8)
        self.assertEqual(self.convos.channel_names, {0: "Public", 3: "#wx-test"})

    async def test_unknown_or_badly_given(self):
        self.assertEqual(self.control.do("factory_reset", {}), "The console can't do that.")
        self.assertEqual(self.control.do("snapshot", {}), "The console can't do that.")
        self.assertEqual(self.control.do("reset_path", {}), "Say the to.")
        self.assertEqual(self.control.do("reset_path", {"to": "dm" + "f" * 12}),
                         "That contact isn't on the radio any more.")
        self.assertEqual(self.control.do("node_status", {"to": "dm" + DANA}),
                         "Only repeaters, room servers and sensors answer that.")

    async def test_paths(self):
        self.assertEqual(await self.run_it("reset_path", to="dm" + DANA),
                         ("done", ["Dana: path reset; the next message floods to find one."]))
        self.assertEqual(self.radio.paths_reset, [full_key(DANA)])
        self.assertEqual(await self.run_it("find_path", to="dm" + DANA),
                         ("done", ["There: Hilltop (a1) → Ridge (b2) (2 hops)", "Back: direct"]))
        self.radio.path_answer = None
        self.assertEqual(await self.run_it("find_path", to="dm" + DANA),
                         ("failed", ["Find a path to Dana: no answer; it may be out of range"]))

    async def test_trace(self):
        self.assertEqual(await self.run_it("trace", to="dm" + DANA),
                         ("done", ["Hilltop (a1): SNR 8 dB", "Ridge (b2): SNR 5.5 dB", "back here: SNR 4.25 dB"]))
        self.assertIn(("trace", "a1,b2"), self.radio.calls)
        self.radio.details[full_key(DANA)]["out_path_len"] = 0
        self.assertEqual(self.control.do("trace", {"to": "dm" + DANA}),
                         "Dana is heard directly: there are no repeaters to trace.")
        self.radio.details[full_key(DANA)]["out_path_len"] = -1
        self.assertEqual(self.control.do("trace", {"to": "dm" + DANA}),
                         "No known path to trace yet: find a path first.")

    async def test_share_card_remove(self):
        self.assertEqual(await self.run_it("share", to="dm" + DANA),
                         ("done", ["Shared Dana with radios in direct range."]))
        self.assertEqual(await self.run_it("card", to="dm" + DANA), ("done", ["meshcore://ab"]))
        self.assertEqual(await self.run_it("card", to="self"), ("done", ["meshcore://cd"]))
        self.assertEqual(await self.run_it("remove_contact", to="dm" + DANA),
                         ("done", ["Removed Dana from the radio."]))
        self.assertEqual(self.radio.removed, [full_key(DANA)])

    async def test_adding_contacts(self):
        self.assertEqual(await self.run_it("import_card", card=" meshcore://0a0b "),
                         ("done", ["Contact added from the card."]))
        self.assertIn(("import", bytes.fromhex("0a0b")), self.radio.calls)
        self.assertEqual(self.control.do("import_card", {"card": "meshcore://zz"}),
                         "Paste a contact card: meshcore:// and the hex after it.")
        key = "c3" * 32
        self.radio.pending_contacts = {key: {"public_key": key, "adv_name": "Sam", "type": 1, "last_advert": 5}}
        self.assertEqual([(c["id"], c["name"]) for c in self.control.snapshot()["pending"]],
                         [("pkc3c3c3c3c3c3", "Sam")])
        self.assertEqual(await self.run_it("add_heard", id="pkc3c3c3c3c3c3"), ("done", ["Added Sam."]))
        self.assertEqual(self.radio.pending_contacts, {})
        self.assertEqual(self.control.do("add_heard", {"id": "pkc3c3c3c3c3c3"}),
                         "That node isn't waiting to be added any more.")

    async def test_servers(self):
        self.assertEqual(await self.run_it("login", to="dm" + HILL, password="secret"),
                         ("done", ["Logged in to Hilltop as admin."]))
        self.assertEqual(self.control.snapshot()["logged_in"], {HILL: "admin"})
        self.assertNotIn("secret", self.out.getvalue())
        self.assertEqual(self.control.do("login", {"to": "dm" + HILL, "password": "x" * 16}),
                         "A password is at most 15 characters.")
        status, lines = await self.run_it("node_status", to="dm" + HILL)
        self.assertEqual(status, "done")
        self.assertEqual(lines[0], "up 2h 0m, battery 4.10V, queue 0")
        self.assertEqual(await self.run_it("telemetry", to="dm" + DANA), ("done", ["channel 1: voltage 4.05"]))
        status, lines = await self.run_it("neighbours", to="dm" + HILL)
        self.assertRegex(lines[0], r"^Ridge \(b2b2b2b2\): heard 5m ago, SNR 7.5 dB$")
        self.assertEqual(await self.run_it("access", to="dm" + HILL),
                         ("done", [f"Dana ({DANA}): admin", "eeeeeeeeeeee: guest"]))
        self.assertEqual(await self.run_it("logout", to="dm" + HILL), ("done", ["Logged out of Hilltop."]))
        self.assertEqual(self.control.snapshot()["logged_in"], {})
        self.radio.login_answer = None
        self.assertEqual(await self.run_it("login", to="dm" + HILL, password="wrong"),
                         ("failed", ["Log in to Hilltop: no answer, or the password was wrong"]))
        self.radio.status_answer = None
        self.assertEqual(await self.run_it("node_status", to="dm" + HILL),
                         ("failed", ["Status of Hilltop: no answer; log in first, or it may be out of range"]))

    async def test_radio_settings(self):
        self.assertEqual(await self.run_it("set_name", name="Hill Node"),
                         ("done", ["Named Hill Node. Other radios see it after the next advert."]))
        self.assertEqual((self.radio.self_info["name"], self.convos.node_name), ("Hill Node", "Hill Node"))
        self.assertEqual(self.control.do("set_name", {"name": "x" * 32}), "A name is 1 to 31 bytes.")
        self.assertEqual(await self.run_it("set_power", power="20"), ("done", ["TX power 20 dBm."]))
        self.assertEqual(self.control.do("set_power", {"power": 23}), "TX power is 1 to 22 dBm on this radio.")
        self.assertEqual(self.control.do("set_power", {"power": 2.5}), "Give the power as a whole number.")
        self.assertEqual(await self.run_it("set_position", lat=32.45, lon="-99.73", share=True),
                         ("done", ["Position 32.45000, -99.73000; in adverts."]))
        self.assertEqual(self.radio.self_info["adv_loc_policy"], 1)
        self.assertEqual(self.control.do("set_position", {"lat": 91, "lon": 0}),
                         "Latitude is -90 to 90, longitude -180 to 180.")
        status, lines = await self.run_it("set_radio", preset="USA")
        self.assertEqual(status, "done")
        self.assertIn(("set_radio", (910.525, 62.5, 7, 5)), self.radio.settings_calls)
        self.assertEqual(self.radio.settings_calls[-1], ("reboot", ()))
        self.assertEqual(await self.run_it("sync_clock"), ("done", [self.jobs.runs[-1]["messages"][0]]))
        status, lines = await self.run_it("reboot")
        self.assertEqual((status, lines[0][:20]), ("done", "Rebooting the radio;"))

    async def test_manual_add_watches_for_admins(self):
        self.assertEqual((await self.run_it("manual_add", on=True))[0], "done")
        self.assertTrue(self.radio.self_info["manual_add_contacts"])
        self.assertIn(EventType.NEW_CONTACT, self.radio.handlers)
        await self.run_it("manual_add", on=False)
        await self.run_it("manual_add", on=True)
        self.assertEqual(len(self.radio.handlers[EventType.NEW_CONTACT]), 1)  # watched once
        self.assertEqual(self.control.do("manual_add", {"on": "yes"}), "Say on or off.")

    async def test_stats(self):
        status, lines = await self.run_it("stats")
        self.assertEqual(status, "done")
        self.assertEqual(lines[0], "up 1d 2h, battery 4.05V, queue 0, errors 0")
        self.assertIn("noise floor -110 dBm", lines[1])
        self.assertIn("packets received 10 (8 flood, 2 direct), sent 4", lines[2])
        self.assertEqual(lines[3:], ["clock right", "contacts 3 of 350"])

    async def test_channels(self):
        self.assertEqual(await self.run_it("add_channel", name="#ops"), ("done", ["Added #ops in slot 1."]))
        self.assertEqual(self.radio.channels[1], ("#ops", hashtag_secret("#ops")))
        status, lines = await self.run_it("add_channel", name="Team", key="5a" * 16)
        self.assertEqual((status, lines),
                         ("done", ["Added Team in slot 2.", f"Its key, for whoever should join: {'5a' * 16}"]))
        rows = {c["name"]: (c["id"], c["private"], c["key"]) for c in self.control.snapshot()["channels"]}
        self.assertEqual((rows["Public"], rows["#ops"], rows["Team"]),
                         (("ch0", False, None), ("ch1", False, None), ("ch2", True, "5a" * 16)))
        self.assertEqual(self.control.do("add_channel", {"name": "Zero", "key": "00" * 16}),
                         "A key of all zeros marks an empty slot; use another.")
        status, lines = await self.run_it("add_channel", name="Made up")
        self.assertEqual(lines[0], "Added Made up in slot 4.")
        self.assertEqual(await self.run_it("add_channel", name="#ops"),
                         ("failed", ["Add channel #ops: that channel is already on the radio"]))
        self.assertEqual(self.control.do("add_channel", {"name": "Team", "key": "abc"}),
                         "A private channel's key is 32 hex digits.")
        self.assertEqual(self.control.do("add_channel", {"name": "#x", "key": "5a" * 16}),
                         "A hashtag channel's key comes from its name; leave the key empty.")
        self.assertEqual(self.control.do("remove_channel", {"slot": 0}),
                         "Public stays: every radio needs it to hear the mesh's open channel.")
        self.assertEqual(self.control.do("remove_channel", {"slot": 3}),
                         "That's where the alerts go; change [alerts] channel first.")
        self.assertEqual(self.control.do("remove_channel", {"slot": 7}), "That slot is empty.")
        self.assertEqual(await self.run_it("remove_channel", slot=1), ("done", ["Removed #ops."]))
        self.control.teams = [Team(Channel("Team", bytes.fromhex("5a" * 16)), "#22c55e")]
        rows = {c["name"]: c["team"] for c in self.control.snapshot()["channels"]}
        self.assertEqual((rows["Team"], rows["Public"]), ("Team", None))
        self.assertEqual(self.control.do("remove_channel", {"slot": 2}),
                         "That's a team channel; take it out of [[teams]] in config.toml first.")
        self.assertEqual(self.radio.channels[1], ("", bytes(16)))
        self.assertNotIn(1, self.convos.channel_names)
        self.assertEqual(self.radio.channels[0][1], PUBLIC_SECRET)

    async def test_one_at_a_time(self):
        self.assertIsNone(self.control.do("stats", {}))
        self.assertEqual(self.control.do("stats", {}), "Radio statistics is already running.")
        while self.link._background:
            await asyncio.gather(*self.link._background)


    async def test_command_line(self):
        self.assertEqual(self.control.do("cli", {"to": "dm" + HILL, "command": "get tx"}),
                         "Log in to Hilltop as admin first.")
        await self.run_it("login", to="dm" + HILL, password="")
        self.assertEqual(self.control.do("cli", {"to": "dm" + DANA, "command": "get tx"}),
                         "Only repeaters, room servers and sensors answer that.")
        self.assertEqual(self.control.do("cli", {"to": "dm" + HILL, "command": "  "}), "A command is 1 to 120 bytes.")
        self.assertEqual(await self.run_it("cli", to="dm" + HILL, command=" password  hunter2 "),
                         ("done", ["> 22", "OK"]))
        self.assertIn(("cmd", full_key(HILL), "password hunter2"), self.radio.calls)
        self.assertEqual(self.jobs.snapshot()["runs"][0]["title"], "Command on Hilltop")
        self.assertNotIn("hunter2", self.out.getvalue())
        self.radio.cli_reply = None
        self.assertEqual(await self.run_it("cli", to="dm" + HILL, command="get tx"),
                         ("failed", ["Command on Hilltop: no reply; it may be out of range, or the login has lapsed"]))

    async def test_discover(self):
        self.assertEqual(await self.run_it("discover"), ("done", ["No node in direct range answered."]))
        self.radio.discovered = [
            {"pubkey": "c3" * 32, "node_type": 1, "SNR": 2.5, "RSSI": -100, "SNR_in": 3.0},
            {"pubkey": full_key(HILL), "node_type": 2, "SNR": 9.0, "RSSI": -70, "SNR_in": 8.25}]
        status, lines = await self.run_it("discover")
        self.assertEqual(lines, ["Hilltop (repeater): heard here at SNR 9 dB, RSSI -70 dBm; "
                                 "it heard this node at SNR 8.25 dB",
                                 "c3c3c3c3c3c3 (chat, not added): heard here at SNR 2.5 dB, RSSI -100 dBm; "
                                 "it heard this node at SNR 3 dB"])
        self.assertIn(("discover", 0xFF, False), self.radio.calls)

    async def test_adding_by_kind(self):
        self.assertEqual(self.control.snapshot()["autoadd"],
                         {"chat": False, "repeater": True, "room": False, "sensor": False, "overwrite": False})
        self.assertEqual(self.control.do("set_autoadd", {"chat": True}), "Say on or off for each kind.")
        status, lines = await self.run_it("set_autoadd", chat=True, repeater=True, room=False, sensor=False,
                                          overwrite=True)
        self.assertEqual(lines, ["With manual add on, it adds companions and repeaters by itself.",
                                 "When the contact list is full, the oldest non-favorite makes room."])
        self.assertEqual(self.control.snapshot()["autoadd"]["chat"], True)
        self.radio.autoadd_answer = event(EventType.ERROR, {})  # older firmware
        await self.control.start()
        self.assertIsNone(self.control.snapshot()["autoadd"])
        self.assertEqual(self.control.do("set_autoadd", {}),
                         "This radio's firmware can't add by type; update it to use this.")

    async def test_telemetry_sharing(self):
        self.assertEqual(self.control.snapshot()["telemetry"], {"base": 2, "loc": 0, "env": 1})
        self.assertEqual(self.control.do("set_telemetry", {"base": 3, "loc": 0, "env": 0}),
                         "Say who may have each: 0 no one, 1 contacts allowed it, 2 anyone.")
        self.assertEqual(self.control.do("set_telemetry", {"base": True, "loc": 0, "env": 0}),
                         "Say who may have each: 0 no one, 1 contacts allowed it, 2 anyone.")
        self.assertEqual(await self.run_it("set_telemetry", base=0, loc=2, env=0),
                         ("done", ["Battery: no one", "Location: anyone who asks", "Sensors: no one"]))
        self.assertEqual(self.control.snapshot()["telemetry"], {"base": 0, "loc": 2, "env": 0})

class HelpersTest(unittest.TestCase):
    def test_parse_radio(self):
        self.assertEqual(parse_radio({"preset": "EU/UK (Narrow)"}), (869.618, 62.5, 8, 8))
        self.assertEqual(parse_radio({"freq": "915", "bw": "250", "sf": 10, "cr": "5"}), (915.0, 250, 10, 5))
        for params, why in (({"preset": "Mars"}, "presets"), ({"freq": 100, "bw": 250, "sf": 10, "cr": 5}, "LoRa"),
                            ({"freq": 915, "bw": 200, "sf": 10, "cr": 5}, "bandwidth"),
                            ({"freq": 915, "bw": 250, "sf": 13, "cr": 5}, "SF"),
                            ({"freq": 915, "bw": 250, "sf": 10, "cr": 9}, "CR"), ({}, "Give a preset")):
            with self.subTest(params), self.assertRaisesRegex(ValueError, why):
                parse_radio(params)

    def test_telemetry_lines(self):
        self.assertEqual(telemetry_lines([{"channel": 1, "type": "gps", "value": {"latitude": 32.4}}]),
                         ["channel 1: gps latitude 32.4"])
        self.assertEqual(telemetry_lines(None), ["no telemetry"])

    def test_leaves_out_the_dangerous_ones(self):
        self.assertFalse({"factory_reset", "export_private_key", "import_private_key"} & radio_control.ACTIONS)
