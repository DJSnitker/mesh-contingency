"""Check-ins: radios saying where they are on one channel.

A [checkins] channel in config.toml, e.g. "#contingency-comms", is the
check-in channel. A post there with a position in it, "32.35008, -99.77465"
as many radios send, checks that radio in; a post of "checkout" checks it
out of that channel. The node answers on the channel, "@[Dana] checked in", so the radio
knows it was heard. The [[teams]] channels (see team.py) take check-ins the
same way; those are marked with the team, and the console's map shows them
in its color. Positions anywhere else, a direct message to the node or another
channel, aren't check-ins.

The latest from each radio on each channel is kept in checkins.json, next
to config.toml, across restarts, until it checks out there or someone at the
console clears it; the console shows each on its map, so a radio checked in
with two teams has two pins. Each also says where it is in words, from
the map's roads (see streets.py): "S 14th St & Sayles Blvd". That's worked
out on this computer, with no network, once the map is ready.

A radio is known by its key when one contact has the name it posts under,
and by that name otherwise.

The log says who checked in or out, never their position, the streets near
it, or what else the message said.
"""

import re
import time

from .alerts import parse_channel

CHECKINS_FILE = "checkins.json"
CHECKINS_KEYS = {"channel"}
# A radio sending its position now and then is answered at most once in this
# many seconds, so the node doesn't double the channel's traffic.
REPLY_EVERY = 300
KEY_PREFIX = 12
CHECKOUT = re.compile(r"\s*check\s*-?\s*out\s*[.!]?\s*", re.IGNORECASE)

# Two decimal numbers, latitude then longitude, each with two or more places
# (so "10, 20" or a time isn't taken for one), and an N/S or E/W if the radio
# writes them that way: "32.35008, -99.77465", "32.35008,-99.77465",
# "32.35008 -99.77465", "32.35008N 99.77465W", and inside a link or a sentence.
POSITION = re.compile(
    r"(?<![\d.])([-+]?\d{1,2}\.\d{2,})\s*°?\s*([NS])?"
    r"\s*[,;\s]\s*"
    r"([-+]?\d{1,3}\.\d{2,})\s*°?\s*([EW])?(?![\d.])",
    re.IGNORECASE)


def load_checkins(config):
    """The check-in channel from [checkins] channel in config.toml, or None
    if there isn't one. Exits on a mistake."""
    section = config.get("checkins", {})
    if not isinstance(section, dict) or set(section) - CHECKINS_KEYS:
        raise SystemExit(f"[checkins] may only set {', '.join(sorted(CHECKINS_KEYS))}.")
    if "channel" not in section:
        return None
    try:
        return parse_channel(section["channel"])
    except ValueError as e:
        raise SystemExit(f"[checkins] channel {e}.") from None


def parse_position(text):
    """(lat, lon) for the first position in text, or None."""
    for match in POSITION.finditer(text or ""):
        lat, ns, lon, ew = match.groups()
        lat, lon = float(lat), float(lon)
        if ns:
            lat = -abs(lat) if ns.upper() == "S" else abs(lat)
        if ew:
            lon = -abs(lon) if ew.upper() == "W" else abs(lon)
        if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0):
            return round(lat, 6), round(lon, 6)
    return None


class Checkins:
    """The latest check-in of each radio on each channel, kept in a
    state.Store: a radio checked in on two teams' channels has two.
    {"radios": {id: {"name", "key", "lat", "lon", "time", "via", "near", "team"}}},
    id being "k<key prefix>/<channel>" or "n<name>/<channel>"; "via" is the
    channel, "near" is left out until the map can say, and "team" is there
    only for a check-in on a team channel: its name."""

    def __init__(self, store, contacts=None, locate=None):
        self.store = store
        self.contacts = contacts or (lambda: {})  # () -> the radio's contacts, {key: contact}
        self.locate = locate or (lambda lat, lon: None)  # where a position is in words; None until it can say
        if not isinstance(self.store.data.get("radios"), dict):
            self.store.data["radios"] = {}
        # Before, one check-in per radio, id "k<key prefix>" or "n<name>": give each its channel.
        old = [radio_id for radio_id, radio in self.radios.items()
               if "/" not in radio_id and isinstance(radio, dict) and radio.get("via")]
        for radio_id in old:
            radio = self.radios.pop(radio_id)
            self.radios.setdefault(f"{radio_id}/{radio['via']}", radio)
        if old:
            self.store.save()

    @property
    def radios(self):
        return self.store.data["radios"]

    def _prefix(self, name):
        """The key prefix of the one contact called name, or None."""
        same_name = [c for c in self.contacts().values() if c.get("adv_name") == name]
        if len(same_name) != 1:
            return None
        return same_name[0].get("public_key", "").lower()[:KEY_PREFIX] or None

    def checkin(self, name, text, via, when=None, team=None):
        """A post from name (the name it gave) on the channel via; team is
        the team's name if it's a team channel. True if it had a position,
        and checked the radio in."""
        position = parse_position(text)
        if not name or position is None:
            return False
        prefix = self._prefix(name)
        if prefix:
            self.radios.pop(f"n{name}/{via}", None)  # heard by name before
        radio = self.radios[f"k{prefix}/{via}" if prefix else f"n{name}/{via}"] = {
            "name": name, "key": prefix, "lat": position[0], "lon": position[1],
            "time": time.time() if when is None else when, "via": via}
        if team:
            radio["team"] = team
        self._place(radio)
        self.store.save()
        print(f"[check-in] {f'{prefix} ' if prefix else ''}{name} on {via}", flush=True)
        return True

    def checkout(self, name, via):
        """Forget the check-in on the channel via of the radio posting as
        name, by its key or its name; its check-ins on other channels stay.
        True if there was one."""
        prefix = self._prefix(name)
        ids = ([f"k{prefix}/{via}"] if prefix else []) + [f"n{name}/{via}"]
        gone = [self.radios.pop(radio_id) for radio_id in ids if radio_id in self.radios]
        if gone:
            self.store.save()
            print(f"[check-in] {f'{prefix} ' if prefix else ''}{name} checked out of {via}", flush=True)
        return bool(gone)

    def _place(self, radio):
        """Add where the radio is in words, if the map can say. True if it did."""
        near = self.locate(radio["lat"], radio["lon"])
        if near is None:
            return False
        radio["near"] = near
        return True

    def snapshot(self):
        """Every check-in, newest first, each with its "id". Those heard
        before the map was ready get their streets now."""
        if any([self._place(radio) for radio in self.radios.values() if "near" not in radio]):
            self.store.save()
        rows = [{"id": radio_id, **radio} for radio_id, radio in self.radios.items()]
        return sorted(rows, key=lambda row: -row["time"])

    def clear(self, radio_id):
        """Forget one check-in. Returns None, or why not."""
        radio = self.radios.pop(radio_id, None)
        if radio is None:
            return "That check-in was already cleared."
        self.store.save()
        print(f"[console] cleared the check-in of {radio['name']}", flush=True)
        return None


class CheckinChannel:
    """The check-in channel: its posts check radios in and out, and each is
    answered there, "@[Dana] checked in", a radio's check-ins at most once
    per REPLY_EVERY. team: the team's name, if it's a team channel, whose
    check-ins are marked with it."""

    def __init__(self, checkins, channel, slot, clock=time.monotonic, team=None):
        self.checkins = checkins
        self.channel = channel  # an alerts.Channel
        self.slot = slot  # its slot on the radio
        self.clock = clock
        self.team = team
        self._answered = {}  # name -> clock() of the last "checked in"

    def heard(self, slot, name, text, when=None):
        """A post on the radio's channel slot, from name. The reply to post
        on the channel, or None."""
        if slot != self.slot or not name:
            return None
        if CHECKOUT.fullmatch(text or ""):
            self._answered.pop(name, None)
            done = self.checkins.checkout(name, self.channel.name)
            return f"@[{name}] {'checked out' if done else 'you were not checked in'}"
        if not self.checkins.checkin(name, text, self.channel.name, when, team=self.team):
            return None
        now = self.clock()
        if now - self._answered.get(name, -REPLY_EVERY) < REPLY_EVERY:
            print(f"  -> not replying (replied within {REPLY_EVERY}s)", flush=True)
            return None
        self._answered[name] = now
        return f"@[{name}] checked in"
