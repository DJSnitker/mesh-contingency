"""The node's internet connection: checking it, telling the admins when it
goes down, and taking it down and back up to try to fix it.

The watcher ([internet] in config.toml) checks every_hours. The internet is
up if any of a few well-known servers takes a connection by address, and
names can be looked up. One failed try isn't an outage: it tries again for
about a minute first. Then each admin gets a direct message, once per outage
(again at the next check if it wasn't delivered), and another when a check
finds it back. The outage is kept in internet.json next to config.toml, so a
restart doesn't repeat the message.

A reset (the internet command) goes through NetworkManager's nmcli. The
radio is on USB, so the mesh keeps working meanwhile. The device is [internet]
device, or the one the internet goes through, or went through at the last
check that worked.

NetworkManager lets someone logged in at the computer control the network,
but a service running with nobody logged in needs a polkit rule (see the
README); reset_problem() says so at startup.
"""

import asyncio
import os
import subprocess
import time
from dataclasses import dataclass

from mesh_commands import MAX_REPLY_LEN

from .state import duration

INTERNET_FILE = "internet.json"
INTERNET_KEYS = {"every_hours", "device"}
DEFAULT_EVERY_HOURS = 1
# Public DNS servers, which also answer on the HTTPS port: any one will do.
SERVERS = ("1.1.1.1", "8.8.8.8", "9.9.9.9", "2606:4700:4700::1111")
# Names to look up, to check DNS: any one will do.
NAMES = ("api.weather.gov", "example.com")
PROBE_SECONDS = 5
# Tries before it counts as an outage, and seconds between them.
TRIES, TRY_GAP = 4, 20
# The same after a reset, while the connection settles.
RESET_TRIES, RESET_GAP = 6, 10
# Tries at bringing the connection back up, seconds between them, and how
# long nmcli may take over each.
UP_TRIES, UP_GAP = 3, 10
NMCLI_SECONDS = 45
# The kinds of network device to pick from, as nmcli names them.
DEVICE_TYPES = ("ethernet", "wifi", "gsm")
ROUTES = "/proc/net/route"


class ResetError(Exception):
    """The connection couldn't be reset; the message says why."""


@dataclass(frozen=True)
class InternetSettings:
    every_hours: float = DEFAULT_EVERY_HOURS  # 0 for no checks
    device: str = None  # the network device to reset, or None to work it out


def load_internet(config):
    """InternetSettings from [internet] in config.toml. Exits on a mistake."""
    section = config.get("internet", {})
    if not isinstance(section, dict) or set(section) - INTERNET_KEYS:
        raise SystemExit(f"[internet] may only set {', '.join(sorted(INTERNET_KEYS))}.")
    hours = section.get("every_hours", DEFAULT_EVERY_HOURS)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not (hours == 0 or 0.25 <= hours <= 168):
        raise SystemExit("[internet] every_hours must be a number of hours from 0.25 to 168, or 0 for never.")
    device = section.get("device")
    if device is not None and (not isinstance(device, str) or not device.strip() or device.startswith("-")):
        raise SystemExit('[internet] device must be a network device, e.g. "wlan0".')
    return InternetSettings(hours, device.strip() if device else None)


# --- is it up?

async def _any(tries):
    """True as soon as one of these coroutines returns without an OSError,
    within PROBE_SECONDS; False if none does."""
    tasks = [asyncio.create_task(t) for t in tries]
    try:
        for done in asyncio.as_completed(tasks, timeout=PROBE_SECONDS):
            try:
                await done
                return True
            except OSError:  # TimeoutError too
                continue
        return False
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _connect(server):
    _, writer = await asyncio.open_connection(server, 443)
    writer.close()


async def internet_problem():
    """Why the internet isn't working, or None if it is."""
    if not await _any(_connect(server) for server in SERVERS):
        return "no connection"
    loop = asyncio.get_running_loop()
    if not await _any(loop.getaddrinfo(name, 443) for name in NAMES):
        return "connected, but DNS isn't working"
    return None


# --- taking it down and back up

def nmcli(*args):
    """Run nmcli and return what it prints. Raises ResetError."""
    try:
        done = subprocess.run(["nmcli", "--wait", str(NMCLI_SECONDS), *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace", timeout=NMCLI_SECONDS + 10,
                              env={**os.environ, "LC_ALL": "C"})
    except FileNotFoundError:
        raise ResetError("this computer has no NetworkManager (nmcli)") from None
    except subprocess.TimeoutExpired:
        raise ResetError("nmcli took too long") from None
    except OSError as e:
        raise ResetError(f"couldn't run nmcli: {e}") from None
    if done.returncode:
        lines = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise ResetError(lines[0].removeprefix("Error: ") if lines else f"nmcli failed ({done.returncode})")
    return done.stdout


def reset_problem():
    """Why the connection can't be reset on this computer, or None."""
    try:
        for line in nmcli("-t", "-f", "PERMISSION,VALUE", "general", "permissions").splitlines():
            name, _, value = line.partition(":")
            if name == "org.freedesktop.NetworkManager.network-control" and value != "yes":
                return "this account may not control the network (see Internet in the README)"
    except ResetError as e:
        return str(e)
    return None


def default_devices():
    """The devices with a default route, the preferred one first."""
    try:
        with open(ROUTES, encoding="ascii") as f:
            rows = [line.split() for line in f.readlines()[1:]]
    except OSError:
        return []
    # Columns: Iface Destination Gateway Flags RefCnt Use Metric Mask ...
    found = sorted((int(r[6]), r[0]) for r in rows if len(r) > 7 and r[1] == r[7] == "00000000")
    return [name for _, name in found]


def network_devices():
    """{device: (type, state, its connection's UUID or "")} from NetworkManager."""
    devices = {}
    for line in nmcli("-t", "-f", "DEVICE,TYPE,STATE,CON-UUID", "device", "status").splitlines():
        parts = line.rsplit(":", 3)
        if len(parts) == 4:
            devices[parts[0]] = (parts[1], parts[2], parts[3].strip("-"))
    return devices


def pick_device(devices, wanted=None, last=None):
    """The device to reset: wanted if set, else the one the internet goes
    through, else last, else the only one it could be. Raises ResetError."""
    if wanted:
        if wanted not in devices:
            raise ResetError(f"no network device {wanted}")
        return wanted
    usable = [name for name, (kind, state, _) in devices.items()
              if kind in DEVICE_TYPES and state != "unmanaged" and "externally" not in state]
    for name in (*default_devices(), last):
        if name in usable:
            return name
    connected = [name for name in usable if devices[name][2]]
    ready = [name for name in usable if devices[name][1] != "unavailable"]  # e.g. a cable plugged in
    choices = connected or ready or usable
    if not choices:
        raise ResetError("NetworkManager has no network device to reset")
    if len(choices) > 1:
        raise ResetError(f"can't tell which device to reset ({', '.join(choices)}); set [internet] device")
    return choices[0]


def reset_connection(wanted=None, last=None):
    """Take the internet connection down and bring it back up (only up, if
    it's down already). Returns the device. Raises ResetError."""
    devices = network_devices()
    device = pick_device(devices, wanted, last)
    uuid = devices[device][2]
    if uuid:
        print(f"Internet: taking {device} down", flush=True)
        try:
            nmcli("device", "disconnect", device)
        finally:
            # A device taken down by hand stays down. Undo that at once, so
            # NetworkManager brings it back even if the bot stops here.
            try:
                nmcli("device", "set", device, "autoconnect", "yes")
            except ResetError as e:
                print(f"Internet: couldn't turn autoconnect back on for {device} ({e})", flush=True)
    print(f"Internet: bringing {device} up", flush=True)
    for left in reversed(range(UP_TRIES)):
        try:
            if uuid:
                nmcli("connection", "up", "uuid", uuid, "ifname", device)
            else:
                nmcli("device", "connect", device)
            break
        except ResetError as e:
            print(f"Internet: {device} didn't come up ({e})", flush=True)
            if not left:
                raise ResetError(f"{device} didn't come back up: {e}") from None
        uuid = ""  # next, whichever connection NetworkManager thinks best
        time.sleep(UP_GAP)
    return device


# --- watching it

class InternetWatcher:
    """Checks the internet, messages the admins about outages, and resets
    the connection."""

    def __init__(self, settings, state, admins, send, hint=None, probe=None, reset=None):
        self.settings = settings
        self.admins = admins  # their public keys
        self.send = send  # async send(public key, text, what) -> True if delivered
        self.hint = hint  # the command that resets the connection, if it's enabled
        self.probe = probe or internet_problem
        self.reset = reset or reset_connection
        # {"down_since": time of the outage going on, "told": [admins told of
        # it], "device": the one it last worked through}
        self.store = state.store(INTERNET_FILE)
        self._lock = asyncio.Lock()  # so a check doesn't take a reset for an outage
        self._resetting = None

    def describe(self):
        """For startup."""
        return f"every {self.settings.every_hours:g} hour(s), telling the admins if it's down"

    @property
    def resetting(self):
        return self._resetting is not None and not self._resetting.done()

    def down_for(self):
        """" for 2h 5m" in an outage a check has found, or ""."""
        since = self.store.data.get("down_since")
        seconds = time.time() - since if since else 0
        return f" for {duration(seconds)}" if seconds >= 60 else ""

    async def now(self):
        """"up", or "down for 2h 5m (no connection)", from one try now."""
        problem = await self.probe()
        return f"down{self.down_for()} ({problem})" if problem else "up"

    async def _settled(self, tries, gap):
        """Why it's down, or None as soon as one of the tries works."""
        problem = await self.probe()
        while problem and (tries := tries - 1) > 0:
            await asyncio.sleep(gap)
            problem = await self.probe()
        return problem

    async def _tell(self, key, text, what):
        if len(text) > MAX_REPLY_LEN:  # nmcli's reason can be long
            text = text[:MAX_REPLY_LEN - 3] + "..."
        try:
            return await self.send(key, text, what=what)
        except Exception as e:  # the radio
            print(f"Internet: couldn't message {key[:12]} ({e or type(e).__name__})", flush=True)
            return False

    async def check(self):
        """One round: check, and tell the admins what's changed."""
        async with self._lock:
            problem = await self._settled(TRIES, TRY_GAP)
        await self.update(problem)

    async def update(self, problem, asked=None):
        """Note that the internet is down (why) or up (None), and message
        the admins not told yet, except the one who asked, if any."""
        if problem is None:
            await self._up(asked)
        else:
            await self._down(problem, asked)

    async def _up(self, asked):
        data = self.store.data
        was_down = self.down_for() or " briefly"
        since, told = data.pop("down_since", None), data.pop("told", [])
        device = next(iter(default_devices()), None) or data.get("device")
        if since or device != data.get("device"):
            data["device"] = device
            self.store.save()
        if not since:
            return
        print(f"Internet: back up (was down{was_down})", flush=True)
        for key in told:
            if key in self.admins and key != asked:
                await self._tell(key, f"internet: back up (was down{was_down})", "internet notice")

    async def _down(self, problem, asked):
        data = self.store.data
        if not data.get("down_since"):
            data.update(down_since=time.time(), told=[])
            print(f"Internet: down ({problem})", flush=True)
        since, told = data["down_since"], data.setdefault("told", [])
        if asked and asked not in told:
            told.append(asked)
        self.store.save()
        text = f"internet: down{self.down_for()} ({problem}). No NWS alerts until it's back."
        if self.hint:
            text += f" To try to fix it: {self.hint}"
        for key in sorted(self.admins - set(told)):
            if data.get("down_since") != since:
                return  # it came back meanwhile
            if await self._tell(key, text, "internet notice") and data.get("down_since") == since:
                told.append(key)
                self.store.save()

    def start_reset(self, key):
        """Reset the connection in the background and message this admin how
        it went. Returns False if a reset is already going on."""
        if self.resetting:
            return False
        self._resetting = asyncio.create_task(self._reset(key))
        return True

    async def _reset(self, key):
        async with self._lock:
            try:
                device = await asyncio.to_thread(self.reset, self.settings.device, self.store.data.get("device"))
            except Exception as e:
                # NetworkManager may yet bring it back by itself.
                problem = await self._settled(TRIES, TRY_GAP)
                text = f"internet: {f'down ({problem})' if problem else 'up'}, but the reset failed: {e}"
            else:
                problem = await self._settled(RESET_TRIES, RESET_GAP)
                text = f"internet: reset {device}; " + (f"still down ({problem})" if problem else "it's up")
        print(text, flush=True)
        await self._tell(key, text, "reply")
        await self.update(problem, asked=key)

    async def run(self):
        """Check every every_hours until cancelled, the first time now; a
        failed round is logged and never stops the bot."""
        while True:
            try:
                await self.check()
            except Exception as e:
                print(f"Internet: {e or type(e).__name__}; checking again in {self.settings.every_hours:g} hour(s)",
                      flush=True)
            await asyncio.sleep(self.settings.every_hours * 3600)
