"""The team channels: private channels for the contingency teams.

[[teams]] in config.toml lists them, each with its name, its key (32 hex
digits) and the color its check-ins have on the console's map:

    [[teams]]
    channel = "races-comm"
    key = "..."
    color = "green"     # a name in COLORS, or "#rrggbb"

Only radios with a channel's key hear it, so a team can coordinate relief
off the open channels. The bot joins each at startup: a slot with that key
is used as it is, or the channel is added to the first empty slot. The
console shows them like any channel, with the key under Actions, and won't
remove them.

The log names the channels and their slots, never their keys.

Everything said on them is recorded (TeamLog): each message heard, and each
one the node posts, with when, who it's from and where it went, in data/
next to config.toml, one line per message, written to disk before anything
else happens with it. A file is named for when it was started,
team_20261211-150405.txt, and a new one is started once it would pass
MAX_FILE bytes. Every team channel goes in the same files, each line saying
which. A restart carries on in the newest file, and the console's
conversation for each channel is filled back in from the files; then the
messages the radio kept while the bot was down come in and are recorded
like any other. So a restart loses none of them.

A line is tab-separated:

    2026-12-11T15:04:05-06:00  Dana  races-comm  heard  1765487040  2  7.5  Net at 7

the time it was recorded, from, to (the channel), what happened (heard, or
for the node's own posts sent or failed), the sender's own clock (Unix
seconds, or -), hops (or -), SNR (or -), and the message. Tabs and line
breaks inside a name or message are written as spaces.
"""

import datetime
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .alerts import MAX_CHANNEL_NAME, PUBLIC_SECRET, Channel, hashtag_secret
from .conversations import _hops, split_sender

TEAM_KEYS = {"channel", "key", "color"}
# Named colors for a team's pins, picked to show on the console's dark map.
COLORS = {"green": "#22c55e", "yellow": "#facc15", "blue": "#3b82f6", "red": "#ef4444", "purple": "#a855f7",
          "pink": "#ec4899", "cyan": "#22d3ee", "white": "#f2f5f8", "lime": "#a3e635", "teal": "#14b8a6"}
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


@dataclass(frozen=True)
class Team:
    """A team channel (an alerts.Channel) and its color, "#rrggbb"."""
    channel: Channel
    color: str

    @property
    def name(self):
        return self.channel.name
DATA_DIR = "data"
PREFIX = "team_"
MAX_FILE = 1024 * 1024  # bytes: a new file is started rather than pass it
HEADER = "# time\tfrom\tto\tstatus\tsender_time\thops\tsnr\tmessage\n"


def load_teams(config):
    """The Teams from [[teams]] in config.toml, in order; [] if there are
    none. Exits on a mistake."""
    if "team" in config:
        raise SystemExit("[team] is now [[teams]], a list: rename it to [[teams]] and give it a color "
                         "(see config.example.toml).")
    entries = config.get("teams", [])
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        raise SystemExit("[[teams]] is a list of channels, each with channel, key and color.")
    teams = []
    for number, section in enumerate(entries, 1):
        teams.append(_load_team(section, f"[[teams]] {number}"))
    names = [team.name for team in teams]
    keys = [team.channel.secret for team in teams]
    if len(set(names)) != len(names) or len(set(keys)) != len(keys):
        raise SystemExit("[[teams]] lists a channel twice: each needs its own name and key.")
    return teams


def _load_team(section, where):
    if not isinstance(section, dict) or set(section) - TEAM_KEYS:
        raise SystemExit(f"{where} may only set {', '.join(sorted(TEAM_KEYS))}.")
    if not {"channel", "key"} <= set(section):
        raise SystemExit(f"{where} needs channel (its name) and key (32 hex digits).")
    name, key = section["channel"], section["key"]
    if not isinstance(name, str) or not name.strip() or len(name.strip().encode()) > MAX_CHANNEL_NAME:
        raise SystemExit(f"{where} channel is a name of 1 to {MAX_CHANNEL_NAME} bytes.")
    name = name.strip()
    try:
        secret = bytes.fromhex(key) if isinstance(key, str) else b""
    except ValueError:
        secret = b""
    if len(secret) != 16:
        raise SystemExit(f"{where} key is 32 hex digits; make one in the console (New or join…) if you need one.")
    if not any(secret) or secret == PUBLIC_SECRET or secret == hashtag_secret(name):
        raise SystemExit(f"{where} key must be the channel's own private key, not zeros, Public's, or a "
                         "hashtag channel's.")
    color = section.get("color", "green")
    if not isinstance(color, str) or not (color.lower() in COLORS or HEX_COLOR.fullmatch(color)):
        raise SystemExit(f"{where} color is one of {', '.join(COLORS)}, or \"#rrggbb\".")
    return Team(Channel(name, secret), COLORS.get(color.lower(), color.lower()))


def _clean(value):
    return " ".join(str(value).replace("\t", " ").replace("\r", " ").splitlines()) if value is not None else ""


def _field(value):
    return "-" if value is None else str(value)


def record_team(record, *args):
    """Call a TeamLog's heard or sent; if the disk refuses, say so in the
    log and carry on."""
    try:
        return record(*args)
    except OSError as e:
        print(f"Warning: couldn't record a team channel message ({e.strerror or e}).", flush=True)
        return False


class TeamLog:
    """Records the team channels' messages in data_dir, as the module says.
    channels: {slot: alerts.Channel}, the team channels on the radio."""

    def __init__(self, data_dir, channels, node_name, clock=time.time, max_file=MAX_FILE):
        self.dir = Path(data_dir)
        self.channels = dict(channels)
        self.node_name = node_name
        self.clock = clock
        self.max_file = max_file
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        files = self.files()
        self.path = files[-1] if files else None

    def files(self):
        """The log files, oldest first."""
        return sorted(self.dir.glob(f"{PREFIX}*.txt"))

    # --- recording

    def heard(self, payload):
        """Record a CHANNEL_MSG_RECV payload, if it's on a team channel's slot."""
        channel = self.channels.get(payload.get("channel_idx"))
        if channel is None:
            return False
        sender, text = split_sender(payload.get("text", ""))
        self._write(channel, sender or "?", "heard", text, payload.get("sender_timestamp"), _hops(payload),
                    payload.get("SNR"))
        return True

    def sent(self, slot, text, ok=True):
        """Record a message the node posted on a channel slot, if it's a team channel's."""
        channel = self.channels.get(slot)
        if channel is None:
            return False
        self._write(channel, self.node_name, "sent" if ok else "failed", text, None, None, None)
        return True

    def _write(self, channel, sender, status, text, sender_time, hops, snr):
        when = datetime.datetime.fromtimestamp(self.clock()).astimezone().isoformat(timespec="seconds")
        line = "\t".join([when, _clean(sender), _clean(channel.name), status, _field(sender_time),
                          _field(hops), _field(snr), _clean(text)]) + "\n"
        data = line.encode("utf-8")
        if self.path is None or self.path.stat().st_size + len(data) > self.max_file:
            self._new_file()
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)  # on disk before anything else happens with it
        finally:
            os.close(fd)

    def _new_file(self):
        stamp = datetime.datetime.fromtimestamp(self.clock()).strftime("%Y%m%d-%H%M%S")
        path, n = self.dir / f"{PREFIX}{stamp}.txt", 1
        while path.exists():  # two in one second
            n += 1
            path = self.dir / f"{PREFIX}{stamp}_{n}.txt"  # "_" sorts after "."
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, HEADER.encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        self.path = path

    # --- reading back

    def recent(self, slot, count):
        """The newest count messages recorded on a team channel's slot, oldest
        first, for the console: {"time", "sender", "text", "own", "hops",
        "snr", "status"}."""
        channel = self.channels.get(slot)
        if channel is None:
            return []
        name = _clean(channel.name)
        found = []
        for path in reversed(self.files()):
            lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
                     if line and not line.startswith("#")]
            found[:0] = [entry for entry in (self._entry(line, name) for line in lines) if entry]
            if len(found) >= count:
                break
        return found[-count:] if count else []

    def _entry(self, line, channel_name):
        parts = line.split("\t", 7)
        if len(parts) != 8 or parts[2] != channel_name:
            return None
        when, sender, _, status, _, hops, snr, text = parts
        try:
            stamp = datetime.datetime.fromisoformat(when).timestamp()
            hops = None if hops == "-" else int(hops)
            snr = None if snr == "-" else float(snr)
        except ValueError:
            return None
        own = status != "heard"
        return {"time": stamp, "sender": sender, "text": text, "own": own, "hops": hops, "snr": snr,
                "status": status if own else None}
