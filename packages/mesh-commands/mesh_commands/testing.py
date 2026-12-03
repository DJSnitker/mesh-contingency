"""Test helpers for commands.

    from mesh_commands.testing import FakeMeshCore, make_context

    cmd = MyCommand(make_context("mine", options={"station": "x"}, radio=FakeMeshCore()))
    result = await cmd.execute("some text", Sender("Dana", "d0" * 32))
"""

import asyncio
import hashlib
import time
from types import SimpleNamespace

from meshcore import EventType

from .command import Context
from .permissions import KeyRoles

# The well-known key of MeshCore's default Public channel.
PUBLIC_CHANNEL_SECRET = "8b3387e9c5cdea6ac9e5edbaa115cd72"


def make_context(name, options=None, users=(), admins=(), roles=None, radio=None, commands=None, sent=None,
                 extras=None):
    """A Context like the one Registry.build creates a command with. Give
    the users' and admins' public keys, or any other Roles as roles. Direct
    messages the command sends with ctx.send are added to the `sent` list as
    (public key, text)."""
    sent = sent if sent is not None else []
    return Context(name=name, options=options or {}, radio=radio, commands=commands if commands is not None else {},
                   send=lambda key, text: sent.append((key, text)), roles=roles or KeyRoles(users, admins),
                   extras=extras if extras is not None else {})


def event(event_type, payload=None):
    """A minimal stand-in for meshcore.Event."""
    return SimpleNamespace(type=event_type, payload=payload if payload is not None else {})


def full_key(prefix):
    """The full 64-hex public key the fakes give a contact with this prefix
    (or the key itself, if already full)."""
    return prefix if len(prefix) == 64 else prefix + "00" * 26


def make_contact(prefix, name, node_type=1):
    """A contact record shaped like the ones MeshCore reports."""
    return {
        "public_key": full_key(prefix),
        "type": node_type,
        "flags": 0,
        "out_path_len": -1,
        "out_path_hash_mode": -1,
        "out_path": "",
        "adv_name": name,
        "last_advert": 0,
        "adv_lat": 0.0,
        "adv_lon": 0.0,
        "lastmod": 0,
    }


class FakeCommands:
    def __init__(self, radio):
        self.radio = radio

    async def send_msg_with_retry(self, contact, text):
        self.radio.sent.append((contact["adv_name"], text))
        return self.radio.ack_result

    async def get_contacts(self, lastmod=0):
        self.radio.get_contacts_calls += 1
        # A refresh picks up anything the radio has stored since we last looked.
        self.radio.known.update(self.radio.stored)

    async def set_manual_add_contacts(self, value):
        self.radio.manual_add_calls.append(value)
        if self.radio.manual_add_result.type != EventType.ERROR:
            self.radio.self_info["manual_add_contacts"] = value
        return self.radio.manual_add_result

    async def add_contact(self, contact):
        self.radio.added.append(contact)
        if self.radio.add_contact_result.type != EventType.ERROR:
            self.radio.stored[contact["public_key"]] = contact["adv_name"]
        return self.radio.add_contact_result

    async def remove_contact(self, key):
        self.radio.removed.append(key)
        if self.radio.remove_contact_result.type != EventType.ERROR:
            for known in (self.radio.known, self.radio.stored):
                for k in [k for k in known if full_key(k) == key]:
                    del known[k]
        return self.radio.remove_contact_result

    async def change_contact_flags(self, contact, flags):
        self.radio.flag_changes.append((contact["public_key"], flags))
        if self.radio.flags_result.type != EventType.ERROR:
            self.radio.details.setdefault(contact["public_key"], {})["flags"] = flags
        return self.radio.flags_result

    async def reset_path(self, key):
        self.radio.paths_reset.append(key)
        return self.radio.reset_path_result

    async def _set(self, call, *args, **info):
        self.radio.settings_calls.append((call, args))
        if self.radio.settings_result.type != EventType.ERROR:
            self.radio.self_info.update(info)
        return self.radio.settings_result

    async def set_name(self, name):
        return await self._set("set_name", name, name=name)

    async def set_tx_power(self, val):
        return await self._set("set_tx_power", val, tx_power=val)

    async def set_coords(self, lat, lon):
        return await self._set("set_coords", lat, lon, adv_lat=lat, adv_lon=lon)

    async def set_time(self, val):
        return await self._set("set_time", val)

    async def set_radio(self, freq, bw, sf, cr, repeat=None):
        return await self._set("set_radio", freq, bw, sf, cr, radio_freq=freq, radio_bw=bw, radio_sf=sf, radio_cr=cr)

    async def reboot(self):
        self.radio.settings_calls.append(("reboot", ()))
        return event(EventType.OK)

    async def get_time(self):
        return event(EventType.CURRENT_TIME, {"time": int(self.radio.clock or time.time())})

    async def send_appstart(self):
        return event(EventType.SELF_INFO, dict(self.radio.self_info))

    async def send_advert(self, flood=False):
        self.radio.adverts.append(flood)
        return self.radio.advert_result

    async def send_device_query(self):
        return event(EventType.DEVICE_INFO, {"max_channels": len(self.radio.channels), **self.radio.device_info})

    async def get_bat(self):
        return self.radio.battery_result

    async def get_stats_core(self):
        return self.radio.stats_result

    async def get_channel(self, channel_idx):
        if channel_idx >= len(self.radio.channels):
            return event(EventType.ERROR, {"reason": "not found"})
        name, secret = self.radio.channels[channel_idx]
        return event(EventType.CHANNEL_INFO, {"channel_idx": channel_idx, "channel_name": name,
                                              "channel_secret": secret})

    async def set_channel(self, channel_idx, channel_name, channel_secret=None):
        if channel_secret is None:  # like the library: a key from the name
            channel_secret = hashlib.sha256(channel_name.encode("utf-8")).digest()[:16]
        self.radio.channels[channel_idx] = (channel_name, channel_secret)
        return event(EventType.OK)

    async def send_chan_msg(self, chan, msg):
        self.radio.channel_sent.append((chan, msg))
        return self.radio.channel_result


class FakeMeshCore:
    """Records what the bot asks of the radio and lets tests deliver events."""

    def __init__(self, contacts=None, manual_add_contacts=False):
        # Contacts as {prefix or full public key: name}; a prefix gets full_key(prefix).
        self.known = dict(contacts or {})  # as cached by the library
        # More of a contact's record than its name, by full key, e.g.
        # {"type": 2, "out_path_len": 1, "last_advert": ...}.
        self.details = {}
        self.stored = dict(self.known)  # what the radio itself holds
        self.self_info = {"name": "test-node", "manual_add_contacts": manual_add_contacts, "radio_freq": 910.525,
                          "radio_bw": 62.5, "radio_sf": 7, "radio_cr": 5, "tx_power": 22, "max_tx_power": 22,
                          "adv_lat": 0.0, "adv_lon": 0.0, "adv_loc_policy": 0}
        self.clock = None  # the radio's time, if not the computer's
        self.auto_update_contacts = False
        self.commands = FakeCommands(self)
        self.handlers = {}
        # Channel slots as (name, 16-byte secret); slot 0 is the usual Public
        # channel and the rest are empty.
        self.channels = [("Public", bytes.fromhex(PUBLIC_CHANNEL_SECRET))] + [("", bytes(16))] * 7
        self.listening = asyncio.Event()
        self.disconnected = False
        # Recorded calls
        self.sent = []
        self.added = []
        self.adverts = []
        self.manual_add_calls = []
        self.channel_sent = []  # (slot, text)
        self.removed = []  # keys
        self.paths_reset = []  # keys
        self.flag_changes = []  # (key, flags)
        self.settings_calls = []  # (call, its arguments), for the radio command
        self.get_contacts_calls = 0
        # Results the radio returns
        self.ack_result = event(EventType.MSG_SENT)
        self.manual_add_result = event(EventType.OK)
        self.add_contact_result = event(EventType.OK)
        self.advert_result = event(EventType.OK)
        self.remove_contact_result = event(EventType.OK)
        self.reset_path_result = event(EventType.OK)
        self.flags_result = event(EventType.OK)
        self.settings_result = event(EventType.OK)
        self.channel_result = event(EventType.OK)
        self.device_info = {"max_contacts": 350, "model": "Test Board", "ver": "v1.9"}
        self.battery_result = event(EventType.BATTERY, {"level": 4050})
        self.stats_result = event(EventType.STATS_CORE, {"battery_mv": 4050, "uptime_secs": 93780, "errors": 0,
                                                         "queue_len": 0})

    @property
    def contacts(self):
        return {full_key(k): {**make_contact(k, name), **self.details.get(full_key(k), {})}
                for k, name in self.known.items()}

    def get_contact_by_key_prefix(self, prefix):
        # Like the library: the first contact whose key starts with prefix.
        if not prefix:
            return None
        return next((c for key, c in self.contacts.items() if key.startswith(prefix.lower())), None)

    def subscribe(self, event_type, handler):
        self.handlers.setdefault(event_type, []).append(handler)

    async def deliver(self, event_type, payload):
        for handler in self.handlers.get(event_type, []):
            await handler(event(event_type, payload))

    async def dm(self, prefix, text, **more):
        """Deliver a direct message from the given pubkey prefix; more adds
        to its payload (txt_type, signature)."""
        await self.deliver(EventType.CONTACT_MSG_RECV, {"type": "PRIV", "pubkey_prefix": prefix, "text": text,
                                                        "txt_type": 0, **more})

    async def ensure_contacts(self):
        pass

    async def start_auto_message_fetching(self):
        self.listening.set()

    async def stop_auto_message_fetching(self):
        pass

    async def disconnect(self):
        self.disconnected = True
