"""Running the node's radio from the console: everything the MeshCore app
does for a radio, from the node's own computer, while the bot keeps running.

The page sends {"action": ..., "params": {...}} to /api/radio. Each action
checks what it was given at once (and answers why not), then runs in the
background, shown in the console's list of runs (actions.ConsoleActions)
with what came of it. What the page shows of the radio (its settings,
channels, contacts heard but not added, logins) is in snapshot().

- The radio: its name, TX power, position (and whether adverts carry it),
  frequency settings (a MeshCore preset or the four values; the radio
  reboots to use them), manual-add mode and which kinds of node it still
  adds by itself, who may have its telemetry, its clock, a reboot, and its
  statistics.
- Channels: add a hashtag channel, or a private one with a key (made up if
  none is given), in the first empty slot; remove one. Public and the alert
  channel and the [[teams]] channels can't be removed here. A private channel's key is shown on the
  page, so it can be passed to whoever should join.
- Contacts: add one the radio heard but didn't add (manual-add mode), or
  from a contact card (meshcore://...); remove one; reset its path, find a
  new one, or trace it; share it with radios in range, or show its card;
  ask the nodes in direct range to answer (discovery).
- Repeaters, room servers and sensors: log in (the password goes to the
  radio and nowhere else), and ask for their status, telemetry, neighbours
  and access list; as admin, type commands to its command line; log out.

Left out on purpose: a factory reset, and exporting or importing the radio's
private key. From a browser page, one can't be undone and the other would
hand over the node's identity.

The log says which action ran, never a password, a command typed for a
repeater, or what a reply held.
"""

import asyncio
import random
import secrets
import time

from meshcore import EventType

from .alerts import MAX_CHANNEL_NAME, PUBLIC_SECRET, hashtag_secret, read_channels
from .contacts import NODE_TYPES, TYPE_NAMES, add_admins
from .radio_presets import PRESETS
from .state import ago, duration

LOCAL_SECONDS = 10  # for the radio to answer over USB
MESH_SECONDS = 60  # for a node to answer over the mesh
MAX_NAME_BYTES = 31
MAX_PASSWORD = 15  # MeshCore's longest password
BANDWIDTHS = (7.8, 10.4, 15.6, 20.8, 31.25, 41.7, 62.5, 125, 250, 500)  # kHz
ROLES = {0: "guest", 1: "read-only", 2: "read-write", 3: "admin"}
SERVERS = {NODE_TYPES["repeater"], NODE_TYPES["room"], NODE_TYPES["sensor"]}
MAX_CLI = 120  # bytes in a repeater command
CLI_REPLY = 1  # the txt_type of a repeater's command-line reply
ANY_TYPE = 0xFF  # node discovery: every kind answers
DISCOVER_SECONDS = 15
AUTOADD = {"chat": 0x02, "repeater": 0x04, "room": 0x08, "sensor": 0x10, "overwrite": 0x01}
KIND_WORDS = {"chat": "companions", "repeater": "repeaters", "room": "room servers", "sensor": "sensors"}
SHARING = {"base": "Battery", "loc": "Location", "env": "Sensors"}  # telemetry_mode_<part>
SHARE_WORDS = {0: "no one", 1: "contacts allowed it", 2: "anyone who asks"}
CARD = "meshcore://"


class Refused(Exception):
    """The radio, or the node asked, said no or didn't answer: the message says which."""


async def ask(request, what, seconds=LOCAL_SECONDS):
    """Await a radio request; its Event, or Refused saying what didn't happen."""
    try:
        result = await asyncio.wait_for(request, seconds)
    except TimeoutError:
        raise Refused(f"the radio didn't answer: couldn't {what}") from None
    if result is None or result.type == EventType.ERROR:
        why = getattr(result, "payload", None)
        raise Refused(f"the radio couldn't {what}" + (f" ({why})" if why else ""))
    return result


def _choices():
    """The presets as the console offers them: those with the same four
    settings as one, titled together ("Canada / USA"), in the feed's order."""
    grouped = {}
    for title, *values, _ in PRESETS:
        grouped.setdefault(tuple(values), []).append(title)
    return [(" / ".join(titles), values) for values, titles in grouped.items()]


CHOICES = _choices()


def matching_presets(freq, bw, sf, cr):
    return [title for title, values in CHOICES if values == (freq, bw, sf, cr)]


def parse_radio(params):
    """(freq, bw, sf, cr) from {"preset": title} or {"freq", "bw", "sf", "cr"};
    raises ValueError saying why not."""
    if params.get("preset"):
        for title, values in CHOICES:
            if params["preset"] in (title, *title.split(" / ")):
                return values
        raise ValueError("That isn't one of MeshCore's presets.")
    try:
        freq, bw = float(params["freq"]), float(params["bw"])
        sf, cr = int(params["sf"]), int(params["cr"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Give a preset, or the frequency, bandwidth, SF and CR.") from None
    if not 150 <= freq <= 960:
        raise ValueError(f"{freq:g} MHz isn't a LoRa frequency (150 to 960).")
    if bw not in BANDWIDTHS:
        raise ValueError(f"The bandwidth must be one of {', '.join(f'{b:g}' for b in BANDWIDTHS)} kHz.")
    if not 5 <= sf <= 12:
        raise ValueError("SF is 5 to 12.")
    if not 5 <= cr <= 8:
        raise ValueError("CR is 5 to 8.")
    return freq, int(bw) if bw.is_integer() else bw, sf, cr


def radio_text(freq, bw, sf, cr):
    return f"{freq:g} MHz, BW {bw:g} kHz, SF{sf}, CR{cr}"


def telemetry_lines(lpp):
    """MeshCore telemetry (Cayenne LPP, as the library decodes it) as lines."""
    lines = []
    for item in lpp or []:
        value = item.get("value")
        if isinstance(value, dict):
            value = ", ".join(f"{k} {v}" for k, v in value.items())
        lines.append(f"channel {item.get('channel')}: {item.get('type')} {value}")
    return lines or ["no telemetry"]


class RadioControl:
    def __init__(self, mc, chat, jobs, conversations, alert_channel=None, admins=(), teams=()):
        self.mc = mc
        self.chat = chat  # finds contacts as the page names them
        self.jobs = jobs  # actions.ConsoleActions: where runs are shown
        self.conversations = conversations
        self.alert_channel = alert_channel  # alerts.Channel, kept off the remove list
        self.teams = list(teams)  # [[teams]]'s team.Teams, likewise
        self.admins = admins
        self.device = {}  # the radio's model, firmware and limits, asked for at start
        self.channels = []  # [(name, 16-byte key)] by slot, as last read
        self.logged_in = {}  # full key -> role, for nodes logged in to from here
        self._watching_admins = bool(mc.self_info.get("manual_add_contacts"))
        self.autoadd = None  # the radio's auto-add flags, if its firmware has them

    async def start(self):
        """Learn the radio's model and channels, for the page."""
        try:
            self.device = (await ask(self.mc.commands.send_device_query(), "say what it is")).payload or {}
        except Refused:
            self.device = {}
        await self._read_autoadd()
        await self._read_channels()

    # --- what the page is shown

    def snapshot(self):
        info = self.mc.self_info
        values = [info.get(k) for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")]
        heard = []
        for contact in getattr(self.mc, "pending_contacts", {}).values():
            key = contact.get("public_key", "").lower()
            heard.append({"id": f"pk{key[:12]}", "name": contact.get("adv_name") or key[:12],
                          "type": TYPE_NAMES.get(contact.get("type"), ""), "heard": contact.get("last_advert")})
        return {
            "name": info.get("name", ""), "tx_power": info.get("tx_power"), "max_tx_power": info.get("max_tx_power"),
            "freq": values[0], "bw": values[1], "sf": values[2], "cr": values[3],
            "preset": next(iter(matching_presets(*values)), None) if None not in values else None,
            "presets": [title for title, _ in CHOICES],
            "lat": info.get("adv_lat"), "lon": info.get("adv_lon"), "share_position": bool(info.get("adv_loc_policy")),
            "manual_add": bool(info.get("manual_add_contacts")),
            "autoadd": None if self.autoadd is None else {name: bool(self.autoadd & bit)
                                                          for name, bit in AUTOADD.items()},
            "telemetry": {part: info.get(f"telemetry_mode_{part}") for part in SHARING},
            "model": self.device.get("model"), "firmware": " ".join(
                str(self.device[k]) for k in ("ver", "fw_build") if self.device.get(k)) or None,
            "channels": [self._channel_row(slot, name, key)
                         for slot, (name, key) in enumerate(self.channels) if name or any(key)],
            "max_channels": len(self.channels) or None,
            "pending": sorted(heard, key=lambda c: -(c["heard"] or 0)),
            "logged_in": {key[:12]: role for key, role in self.logged_in.items()},
        }

    def _channel_row(self, slot, name, key):
        """A channel for the page. A private one's key comes with it, for
        whoever should join; a hashtag channel's key is its name."""
        private = key != PUBLIC_SECRET and key != hashtag_secret(name)
        return {"slot": slot, "id": f"ch{slot}", "name": name or f"slot {slot}", "public": key == PUBLIC_SECRET,
                "alert": self._is_alert(key), "team": self._team_of(key), "private": private,
                "key": key.hex() if private else None}

    def _is_alert(self, key):
        return self.alert_channel is not None and key == self.alert_channel.secret

    def _team_of(self, key):
        """The name of the team whose channel has this key, or None."""
        return next((team.name for team in self.teams if team.channel.secret == key), None)

    # --- the page's requests

    def do(self, action, params):
        """Start an action. Returns None once it's started, or why it can't be."""
        method = getattr(self, f"_{action}", None) if action in ACTIONS else None
        if method is None:
            return "The console can't do that."
        try:
            return method(params)
        except ValueError as e:
            return str(e)

    def _start(self, key, title, work):
        """Start work (a coroutine function returning [lines]) as a run;
        Refused from it is shown as why it failed."""
        async def run():
            print(f"[console] radio {key.split(':')[0]}", flush=True)
            try:
                return True, await work()
            except Refused as e:
                return False, [f"{title}: {e}"]
        return self.jobs.start(f"radio:{key}", title, run)

    def _contact(self, params, servers_only=False):
        contact, why = self.chat.find(text(params, "to"))
        if why:
            raise ValueError(why)
        if servers_only and contact.get("type") not in SERVERS:
            raise ValueError("Only repeaters, room servers and sensors answer that.")
        return contact

    @staticmethod
    def _label(contact):
        return contact.get("adv_name") or contact["public_key"][:12]

    def _name_of(self, prefix):
        """The contact a path hash or key prefix stands for, if just one does."""
        prefix = prefix.lower()
        names = [self._label(c) for c in self.mc.contacts.values() if c.get("public_key", "").startswith(prefix)]
        return f"{names[0]} ({prefix})" if len(names) == 1 else prefix

    # contacts

    def _reset_path(self, params):
        contact = self._contact(params)

        async def work():
            await ask(self.mc.commands.reset_path(contact["public_key"]), "reset the path")
            return [f"{self._label(contact)}: path reset; the next message floods to find one."]
        return self._start(f"path:{contact['public_key']}", f"Reset path to {self._label(contact)}", work)

    def _find_path(self, params):
        contact = self._contact(params)

        async def work():
            try:
                found = await asyncio.wait_for(self.mc.commands.send_path_discovery_sync(contact), MESH_SECONDS)
            except TimeoutError:
                found = None
            if found is None:
                raise Refused("no answer; it may be out of range")
            await self._refresh_contacts()
            p = found.payload
            return [f"There: {self._hops(p.get('out_path', ''), p.get('out_path_hash_len', 1))}",
                    f"Back: {self._hops(p.get('in_path', ''), p.get('in_path_hash_len', 1))}"]
        return self._start(f"path:{contact['public_key']}", f"Find a path to {self._label(contact)}", work)

    def _hops(self, path_hex, hash_len):
        size = max(1, int(hash_len)) * 2
        hops = [path_hex[i:i + size] for i in range(0, len(path_hex), size)]
        if not hops:
            return "direct"
        return " → ".join(self._name_of(h) for h in hops) + f" ({len(hops)} hop{'s' * (len(hops) != 1)})"

    def _trace(self, params):
        contact = self._contact(params)
        hops = contact.get("out_path_len", -1)
        if hops is None or hops < 0:
            raise ValueError("No known path to trace yet: find a path first.")
        if hops == 0:
            raise ValueError(f"{self._label(contact)} is heard directly: there are no repeaters to trace.")
        size = (contact.get("out_path_hash_mode", 0) + 1) * 2
        path = contact.get("out_path", "")[:hops * size]
        hashes = [path[i:i + size] for i in range(0, len(path), size)]

        async def work():
            tag = random.randint(1, 0xFFFFFFFF)
            sent = await ask(self.mc.commands.send_trace(tag=tag, path=",".join(hashes)), "send the trace")
            wait = max(10, (sent.payload or {}).get("suggested_timeout", 0) / 800)
            found = await self.mc.wait_for_event(EventType.TRACE_DATA, {"tag": tag}, min(wait, MESH_SECONDS))
            if found is None:
                raise Refused("the trace didn't come back")
            nodes = found.payload.get("path", [])
            lines = [f"{self._name_of(n['hash'])}: SNR {n['snr']:g} dB" for n in nodes if "hash" in n]
            if nodes and "hash" not in nodes[-1]:
                lines.append(f"back here: SNR {nodes[-1]['snr']:g} dB")
            return lines or ["the trace came back empty"]
        return self._start(f"trace:{contact['public_key']}", f"Trace to {self._label(contact)}", work)

    def _share(self, params):
        contact = self._contact(params)

        async def work():
            await ask(self.mc.commands.share_contact(contact["public_key"]), "share the contact")
            return [f"Shared {self._label(contact)} with radios in direct range."]
        return self._start(f"share:{contact['public_key']}", f"Share {self._label(contact)}", work)

    def _card(self, params):
        mine = text(params, "to") == "self"
        contact = None if mine else self._contact(params)
        label = "this node" if mine else self._label(contact)

        async def work():
            request = self.mc.commands.export_contact(None if mine else contact["public_key"])
            card = await ask(request, "make the contact card")
            return [card.payload["uri"]]
        return self._start(f"card:{'self' if mine else contact['public_key']}", f"Contact card for {label}", work)

    def _remove_contact(self, params):
        contact = self._contact(params)
        key = contact["public_key"]

        async def work():
            await ask(self.mc.commands.remove_contact(key), "remove the contact")
            self.mc.contacts.pop(key, None)
            self.logged_in.pop(key.lower(), None)
            return [f"Removed {self._label(contact)} from the radio."]
        return self._start(f"remove:{key}", f"Remove {self._label(contact)}", work)

    def _add_heard(self, params):
        wanted = text(params, "id")
        prefix = wanted[2:].lower() if wanted.startswith("pk") else ""
        pending = getattr(self.mc, "pending_contacts", {})
        matches = [c for k, c in pending.items() if prefix and k.lower().startswith(prefix)]
        if len(matches) != 1:
            raise ValueError("That node isn't waiting to be added any more.")
        contact = matches[0]

        async def work():
            await ask(self.mc.commands.add_contact(contact), "add the contact (its contact list may be full)")
            self.mc.pop_pending_contact(contact["public_key"])
            await self._refresh_contacts()
            return [f"Added {self._label(contact)}."]
        return self._start(f"add:{contact['public_key']}", f"Add {self._label(contact)}", work)

    def _import_card(self, params):
        card = "".join(text(params, "card").split())
        hexes = card[len(CARD):] if card.lower().startswith(CARD) else card
        try:
            data = bytes.fromhex(hexes)
        except ValueError:
            raise ValueError(f"Paste a contact card: {CARD} and the hex after it.") from None
        if not data:
            raise ValueError(f"Paste a contact card: {CARD} and the hex after it.")

        async def work():
            await ask(self.mc.commands.import_contact(data), "add the contact from the card")
            await self._refresh_contacts()
            return ["Contact added from the card."]
        return self._start("import", "Add from a contact card", work)

    # repeaters, room servers and sensors

    def _login(self, params):
        contact = self._contact(params, servers_only=True)
        password = params.get("password", "")
        if not isinstance(password, str) or len(password) > MAX_PASSWORD:
            raise ValueError(f"A password is at most {MAX_PASSWORD} characters.")

        async def work():
            try:
                found = await asyncio.wait_for(self.mc.commands.send_login_sync(contact, password), MESH_SECONDS)
            except TimeoutError:
                found = None
            if found is None:
                raise Refused("no answer, or the password was wrong")
            role = "admin" if found.payload.get("is_admin") else "guest"
            self.logged_in[contact["public_key"].lower()] = role
            return [f"Logged in to {self._label(contact)} as {role}."]
        return self._start(f"login:{contact['public_key']}", f"Log in to {self._label(contact)}", work)

    def _logout(self, params):
        contact = self._contact(params, servers_only=True)

        async def work():
            await ask(self.mc.commands.send_logout(contact["public_key"]), "log out")
            self.logged_in.pop(contact["public_key"].lower(), None)
            return [f"Logged out of {self._label(contact)}."]
        return self._start(f"login:{contact['public_key']}", f"Log out of {self._label(contact)}", work)

    def _mesh_request(self, params, kind, title, request, lines, servers_only=True):
        contact = self._contact(params, servers_only)

        async def work():
            try:
                found = await asyncio.wait_for(request(contact), MESH_SECONDS)
            except TimeoutError:
                found = None
            if found is None:
                raise Refused("no answer; log in first, or it may be out of range")
            return lines(found)
        return self._start(f"{kind}:{contact['public_key']}", f"{title} of {self._label(contact)}", work)

    def _node_status(self, params):
        def lines(s):
            return [f"up {duration(s.get('uptime', 0))}, battery {s.get('bat', 0) / 1000:.2f}V, "
                    f"queue {s.get('tx_queue_len', 0)}",
                    f"received {s.get('nb_recv', 0)} ({s.get('recv_flood', 0)} flood, {s.get('recv_direct', 0)} "
                    f"direct), sent {s.get('nb_sent', 0)} ({s.get('sent_flood', 0)} flood, "
                    f"{s.get('sent_direct', 0)} direct)",
                    f"last SNR {s.get('last_snr', 0):g} dB, RSSI {s.get('last_rssi', 0)} dBm, "
                    f"noise floor {s.get('noise_floor', 0)} dBm, airtime {duration(s.get('airtime', 0))}"]
        return self._mesh_request(params, "status", "Status", self.mc.commands.req_status_sync, lines)

    def _telemetry(self, params):
        return self._mesh_request(params, "telemetry", "Telemetry", self.mc.commands.req_telemetry_sync,
                                  telemetry_lines, servers_only=False)

    def _neighbours(self, params):
        def lines(found):
            heard = found.get("neighbours", [])
            return [f"{self._name_of(n['pubkey'])}: heard {ago(time.time() - n['secs_ago'])}, SNR {n['snr']:g} dB"
                    for n in heard] or ["no neighbours"]
        return self._mesh_request(params, "neighbours", "Neighbours", self.mc.commands.req_neighbours_sync, lines)

    def _access(self, params):
        def lines(found):
            return [f"{self._name_of(entry['key'])}: {ROLES.get(entry['perm'] & 3, entry['perm'])}"
                    for entry in found] or ["no one on the access list"]
        return self._mesh_request(params, "access", "Access list", self.mc.commands.req_acl_sync, lines)

    def _cli(self, params):
        contact = self._contact(params, servers_only=True)
        command = " ".join(text(params, "command").split())
        if not command or len(command.encode()) > MAX_CLI:
            raise ValueError(f"A command is 1 to {MAX_CLI} bytes.")
        if self.logged_in.get(contact["public_key"].lower()) != "admin":
            raise ValueError(f"Log in to {self._label(contact)} as admin first.")
        prefix = contact["public_key"].lower()[:12]

        async def work():
            # Its reply comes as a direct message of the command-line kind; listen before sending.
            reply = asyncio.ensure_future(self.mc.wait_for_event(
                EventType.CONTACT_MSG_RECV, {"pubkey_prefix": prefix, "txt_type": CLI_REPLY}, MESH_SECONDS))
            try:
                await ask(self.mc.commands.send_cmd(contact, command), "send the command")
            except Refused:
                reply.cancel()
                raise
            found = await reply
            if found is None:
                raise Refused("no reply; it may be out of range, or the login has lapsed")
            return (found.payload or {}).get("text", "").splitlines() or ["(an empty reply)"]
        # The title and the log never have the command: one may carry a password.
        return self._start(f"cli:{contact['public_key']}", f"Command on {self._label(contact)}", work)

    def _discover(self, params):
        async def work():
            sent = await ask(self.mc.commands.send_node_discover_req(ANY_TYPE, prefix_only=False),
                             "ask nearby nodes")
            tag = sent.payload["tag"].to_bytes(4, "little").hex()
            heard, until = [], time.monotonic() + DISCOVER_SECONDS
            while (left := until - time.monotonic()) > 0:
                found = await self.mc.wait_for_event(EventType.DISCOVER_RESPONSE, {"tag": tag}, min(left, 5))
                if found is None:
                    break
                heard.append(found.payload)
            lines = []
            for n in sorted(heard, key=lambda n: -(n.get("SNR") or -99)):
                key = n.get("pubkey", "").lower()
                known = [c for c in self.mc.contacts.values() if c.get("public_key", "").lower().startswith(key)]
                name = self._label(known[0]) if len(known) == 1 else key[:12]
                lines.append(f"{name} ({TYPE_NAMES.get(n.get('node_type'), 'node')}"
                             f"{'' if known else ', not added'}): heard here at SNR {n.get('SNR', 0):g} dB, "
                             f"RSSI {n.get('RSSI')} dBm; it heard this node at SNR {n.get('SNR_in', 0):g} dB")
            return lines or ["No node in direct range answered."]
        return self._start("discover", "Nearby nodes", work)

    # the radio

    def _set_name(self, params):
        name = text(params, "name").strip()
        if not name or len(name.encode()) > MAX_NAME_BYTES:
            raise ValueError(f"A name is 1 to {MAX_NAME_BYTES} bytes.")

        async def work():
            await ask(self.mc.commands.set_name(name), "set the name")
            await self._refresh_info()
            self.conversations.node_name = name
            return [f"Named {name}. Other radios see it after the next advert."]
        return self._start("name", "Rename the radio", work)

    def _set_power(self, params):
        top = self.mc.self_info.get("max_tx_power") or 30
        power = whole(params, "power")
        if not 1 <= power <= top:
            raise ValueError(f"TX power is 1 to {top} dBm on this radio.")

        async def work():
            await ask(self.mc.commands.set_tx_power(power), "set the TX power")
            await self._refresh_info()
            return [f"TX power {power} dBm."]
        return self._start("power", "TX power", work)

    def _set_position(self, params):
        lat, lon = number(params, "lat"), number(params, "lon")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Latitude is -90 to 90, longitude -180 to 180.")
        share = params.get("share") is True

        async def work():
            await ask(self.mc.commands.set_coords(lat, lon), "set the position")
            await ask(self.mc.commands.set_advert_loc_policy(1 if share else 0), "set whether adverts carry it")
            await self._refresh_info()
            return [f"Position {lat:.5f}, {lon:.5f}; {'in' if share else 'not in'} adverts."]
        return self._start("position", "Position", work)

    def _set_radio(self, params):
        values = parse_radio(params)

        async def work():
            await ask(self.mc.commands.set_radio(*values), "change the frequency settings")
            await ask_quietly(self.mc.commands.reboot())
            return [f"Set {radio_text(*values)}. The radio is rebooting to use them; the bot restarts with it.",
                    "Open the console again in a minute. A node on other settings than the mesh hears no one."]
        return self._start("radio", "Frequency settings", work)

    def _manual_add(self, params):
        on = params.get("on")
        if not isinstance(on, bool):
            raise ValueError("Say on or off.")

        async def work():
            await ask(self.mc.commands.set_manual_add_contacts(on), "change manual-add mode")
            await self._refresh_info()
            if on and not self._watching_admins:
                self._watching_admins = True
                await add_admins(self.mc, self.admins)
            return ["Manual add on: new nodes wait under Heard until you add them; admins' radios are added."
                    if on else "Manual add off: the radio adds every node it hears."]
        return self._start("manual", "Manual add", work)

    def _set_autoadd(self, params):
        if self.autoadd is None:
            raise ValueError("This radio's firmware can't add by type; update it to use this.")
        flags = 0
        for name, bit in AUTOADD.items():
            if not isinstance(params.get(name), bool):
                raise ValueError("Say on or off for each kind.")
            flags |= bit if params[name] else 0

        async def work():
            await ask(self.mc.commands.set_autoadd_config(flags), "change what it adds")
            await self._read_autoadd()
            kinds = [KIND_WORDS[name] for name in AUTOADD if name != "overwrite" and flags & AUTOADD[name]]
            listed = " and ".join([", ".join(kinds[:-1]), kinds[-1]] if len(kinds) > 1 else kinds) or "no one"
            lines = [f"With manual add on, it adds {listed} by itself."]
            if flags & AUTOADD["overwrite"]:
                lines.append("When the contact list is full, the oldest non-favorite makes room.")
            return lines
        return self._start("autoadd", "Adding by kind", work)

    def _set_telemetry(self, params):
        modes = {}
        for part in SHARING:
            mode = params.get(part)
            if mode not in (0, 1, 2) or isinstance(mode, bool):
                raise ValueError("Say who may have each: 0 no one, 1 contacts allowed it, 2 anyone.")
            modes[part] = mode

        async def work():
            infos = dict((await ask(self.mc.commands.send_appstart(), "say its settings")).payload or {})
            infos.update({f"telemetry_mode_{part}": mode for part, mode in modes.items()})
            await ask(self.mc.commands.set_other_params_from_infos(infos), "change what it shares")
            await self._refresh_info()
            return [f"{SHARING[part]}: {SHARE_WORDS[mode]}" for part, mode in modes.items()]
        return self._start("telemetry", "Telemetry sharing", work)

    def _sync_clock(self, params):
        async def work():
            now = int(time.time())
            await ask(self.mc.commands.set_time(now), "set its clock")
            return [f"Clock set to {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}."]
        return self._start("clock", "Set the clock", work)

    def _reboot(self, params):
        async def work():
            await ask_quietly(self.mc.commands.reboot())
            return ["Rebooting the radio; the bot restarts with it. Open the console again in a minute."]
        return self._start("reboot", "Reboot the radio", work)

    def _stats(self, params):
        async def work():
            c = self.mc.commands
            lines = []
            core = await ask_or_none(c.get_stats_core())
            bat = await ask_or_none(c.get_bat())
            millivolts = (bat or {}).get("level") or (core or {}).get("battery_mv")
            if core:
                lines.append(f"up {duration(core.get('uptime_secs', 0))}"
                             + (f", battery {millivolts / 1000:.2f}V" if millivolts else "")
                             + f", queue {core.get('queue_len', 0)}, errors {core.get('errors', 0)}")
            radio = await ask_or_none(c.get_stats_radio())
            if radio:
                lines.append(f"noise floor {radio.get('noise_floor')} dBm, last RSSI {radio.get('last_rssi')} dBm, "
                             f"last SNR {radio.get('last_snr', 0):g} dB, "
                             f"airtime sent {duration(radio.get('tx_air_secs', 0))}, "
                             f"heard {duration(radio.get('rx_air_secs', 0))}")
            packets = await ask_or_none(c.get_stats_packets())
            if packets:
                lines.append(f"packets received {packets.get('recv')} ({packets.get('flood_rx')} flood, "
                             f"{packets.get('direct_rx')} direct), sent {packets.get('sent')} "
                             f"({packets.get('flood_tx')} flood, {packets.get('direct_tx')} direct)"
                             + (f", receive errors {packets['recv_errors']}" if packets.get("recv_errors") else ""))
            clock = await ask_or_none(c.get_time())
            if clock and clock.get("time"):
                off = clock["time"] - time.time()
                lines.append("clock right" if abs(off) < 5 else f"clock {duration(abs(off))} "
                             f"{'ahead' if off > 0 else 'behind'}: Set the clock fixes it")
            lines.append(f"contacts {len(self.mc.contacts)}"
                         + (f" of {self.device['max_contacts']}" if self.device.get("max_contacts") else ""))
            return lines
        return self._start("stats", "Radio statistics", work)

    # channels

    def _add_channel(self, params):
        name = " ".join(text(params, "name").split())
        if not name or len(name.encode()) > MAX_CHANNEL_NAME:
            raise ValueError(f"A channel name is 1 to {MAX_CHANNEL_NAME} bytes.")
        given = text(params, "key", "").strip().lower()
        if name.startswith("#"):
            if given:
                raise ValueError("A hashtag channel's key comes from its name; leave the key empty.")
            key = hashtag_secret(name)
        elif given:
            try:
                key = bytes.fromhex(given)
            except ValueError:
                key = b""
            if len(key) != 16:
                raise ValueError("A private channel's key is 32 hex digits.")
            if not any(key):
                raise ValueError("A key of all zeros marks an empty slot; use another.")
        else:
            key = secrets.token_bytes(16)

        async def work():
            await self._read_channels()
            if any(existing == key for n, existing in self.channels if n or any(existing)):
                raise Refused("that channel is already on the radio")
            empty = next((slot for slot, (n, k) in enumerate(self.channels) if not n and not any(k)), None)
            if empty is None:
                raise Refused("every channel slot is in use; remove one first")
            await ask(self.mc.commands.set_channel(empty, name, key), "add the channel")
            await self._read_channels()
            lines = [f"Added {name} in slot {empty}."]
            if not name.startswith("#"):
                lines.append(f"Its key, for whoever should join: {key.hex()}")
            return lines
        return self._start("channel", f"Add channel {name}", work)

    def _remove_channel(self, params):
        slot = whole(params, "slot")
        if not 0 <= slot < len(self.channels) or not (self.channels[slot][0] or any(self.channels[slot][1])):
            raise ValueError("That slot is empty.")
        name, key = self.channels[slot]
        if key == PUBLIC_SECRET:
            raise ValueError("Public stays: every radio needs it to hear the mesh's open channel.")
        if self._is_alert(key):
            raise ValueError("That's where the alerts go; change [alerts] channel first.")
        if self._team_of(key):
            raise ValueError("That's a team channel; take it out of [[teams]] in config.toml first.")

        async def work():
            await ask(self.mc.commands.set_channel(slot, "", bytes(16)), "remove the channel")
            await self._read_channels()
            return [f"Removed {name or f'slot {slot}'}."]
        return self._start("channel", f"Remove channel {name or slot}", work)

    # keeping what the page shows up to date

    async def _refresh_info(self):
        """Have the radio send its settings again, so self_info shows the change."""
        await ask_or_none(self.mc.commands.send_appstart())

    async def _read_autoadd(self):
        try:
            found = await ask_or_none(self.mc.commands.get_autoadd_config())
        except Exception:  # a radio library without it
            found = None
        self.autoadd = found.get("config") if found else None

    async def _refresh_contacts(self):
        await ask_or_none(self.mc.commands.get_contacts())

    async def _read_channels(self):
        try:
            self.channels = await asyncio.wait_for(read_channels(self.mc), LOCAL_SECONDS * 2)
        except Exception:
            return
        self.conversations.channel_names = {slot: name or f"slot {slot}" for slot, (name, key)
                                            in enumerate(self.channels) if name or any(key)}


ACTIONS = {"reset_path", "find_path", "trace", "share", "card", "remove_contact", "add_heard", "import_card",
           "login", "logout", "node_status", "telemetry", "neighbours", "access", "set_name", "set_power",
           "set_position", "set_radio", "manual_add", "sync_clock", "reboot", "stats", "add_channel",
           "remove_channel", "cli", "discover", "set_autoadd", "set_telemetry"}


async def ask_or_none(request):
    """A radio request's payload, or None if it fails or doesn't answer."""
    try:
        return (await ask(request, "answer")).payload
    except Refused:
        return None


async def ask_quietly(request):
    """For a reboot: the radio may go before it answers."""
    try:
        await asyncio.wait_for(request, LOCAL_SECONDS)
    except Exception:
        pass


def text(params, name, default=None):
    value = params.get(name, default)
    if not isinstance(value, str):
        raise ValueError(f"Say the {name}.")
    return value


def number(params, name):
    value = params.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Give the {name} as a number.")
    try:
        return float(value)
    except ValueError:
        raise ValueError(f"Give the {name} as a number.") from None


def whole(params, name):
    value = number(params, name)
    if not value.is_integer():
        raise ValueError(f"Give the {name} as a whole number.")
    return int(value)
