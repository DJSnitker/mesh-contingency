"""Messages sent from the console, and what the console's page is shown.

The page sends {"to": "ch<slot>" or "dm<key prefix>", "text": ...}. A
channel message goes out as "<node name>: <text>", like an alert; a direct
message is sent to the one contact with that key prefix, retried until the
radio reports an ack. Each is added to the conversations at once, as
"sending", and changed to how it went: "sent" or "failed" on a channel (the
mesh doesn't ack those), "delivered" or "not delivered" to a contact.

A contact can be marked a favorite. The mark is kept on the radio, in bit 0
of the contact's flags, MeshCore's favorite bit; the other bits are left as
they are.

A contact messaged from the console is being chatted with: what they send
back that isn't a command they may run gets no reply (see Dispatcher).

The log says where each message went and how many characters it had, never
its text.
"""

import time

from mesh_commands import MAX_REPLY_LEN
from meshcore import EventType

from .alerts import message_limit
from .contacts import NODE_TYPES, TYPE_NAMES
from .team import record_team

MESSAGEABLE = {NODE_TYPES["chat"], NODE_TYPES["room"]}  # a room server takes posts from who logged in

CONTACTS_EVERY = 60  # seconds between asking the radio for its contacts while the page is open
KEY_PREFIX = 12
HEX = set("0123456789abcdef")
FAVORITE = 0x01  # the favorite bit of a contact's flags


def position(contact):
    """(lat, lon) a contact's adverts give, or (None, None): 0, 0 is what a
    radio sends when it doesn't share where it is."""
    lat, lon = contact.get("adv_lat"), contact.get("adv_lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or (lat, lon) == (0, 0):
        return None, None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None
    return round(lat, 6), round(lon, 6)


class ConsoleChat:
    def __init__(self, mc, link, conversations, team_log=None):
        self.mc = mc
        self.link = link
        self.conversations = conversations
        self.team_log = team_log  # records what's posted on the team channels
        self._contacts_asked = time.monotonic()  # the bot asked for them when it connected

    # --- what the page is shown

    def snapshot(self):
        """The conversations, the radio's contacts and how long a message may be."""
        self._refresh_contacts()
        return {**self.conversations.snapshot(), "contacts": self.contacts(),
                "limits": {"channel": message_limit(self.mc), "direct": MAX_REPLY_LEN}}

    def _refresh_contacts(self):
        """Ask the radio for its contacts now and then, in the background, so
        ones it learned since are listed."""
        now = time.monotonic()
        if now - self._contacts_asked >= CONTACTS_EVERY:
            self._contacts_asked = now
            self.link.in_background(self._get_contacts())

    async def _get_contacts(self):
        try:
            await self.mc.commands.get_contacts()
        except Exception as e:  # the list just stays as it was
            print(f"  (couldn't refresh the console's contacts: {e})", flush=True)

    def contacts(self):
        """The radio's contacts, most recently heard first: {"id", "key",
        "name", "type", "heard" (the time of its last advert, or None), "hops"
        (None if unknown), "can_message", "favorite", "lat", "lon"}; lat and
        lon are where its adverts say it is, from the radio, or None if they
        don't say."""
        rows = []
        for contact in self.mc.contacts.values():
            key = contact.get("public_key", "").lower()
            hops = contact.get("out_path_len", -1)
            rows.append({"id": f"dm{key[:KEY_PREFIX]}", "key": key[:KEY_PREFIX],
                         "name": contact.get("adv_name") or key[:KEY_PREFIX],
                         "type": TYPE_NAMES.get(contact.get("type"), ""),
                         "heard": contact.get("last_advert") or None, "hops": hops if hops >= 0 else None,
                         "can_message": contact.get("type") in MESSAGEABLE,
                         "favorite": bool(contact.get("flags", 0) & FAVORITE),
                         **dict(zip(("lat", "lon"), position(contact), strict=True))})
        return sorted(rows, key=lambda row: (-(row["heard"] or 0), row["name"].lower()))

    # --- sending

    def send(self, to, text):
        """Start sending text to "ch<slot>" or "dm<key prefix>". Returns None
        once it's on its way, or why it can't be sent."""
        text = text.strip()
        if not text:
            return "Type a message first."
        if to.startswith("ch") and to[2:].isdigit():
            return self._to_channel(int(to[2:]), text)
        if to.startswith("dm"):
            return self._to_contact(to, text)
        return "Pick a channel or a contact."

    def _to_channel(self, slot, text):
        name = self.conversations.channel_names.get(slot)
        if name is None:
            return "That channel isn't on the radio."
        limit = message_limit(self.mc)
        if len(text) > limit:
            return f"Too long for one channel message: {len(text)} characters, at most {limit}."
        entry = self.conversations.channel_sent(slot, text, status="sending")
        self.link.in_background(self._post(slot, name, text, entry))
        return None

    async def _post(self, slot, name, text, entry):
        print(f"[console] message to {name} ({len(text)} chars)", flush=True)
        try:
            res = await self.mc.commands.send_chan_msg(slot, text)
            failed = res.type == EventType.ERROR
        except Exception:
            failed = True
        entry["status"] = "failed" if failed else "sent"
        if self.team_log is not None:
            record_team(self.team_log.sent, slot, text, not failed)
        print(f"  (message to {name} {'not sent: the radio refused it' if failed else 'sent'})", flush=True)

    def find(self, to):
        """(the one contact "dm<key prefix>" names, None), or (None, why not)."""
        prefix = to[2:].lower() if to.startswith("dm") else ""
        if len(prefix) != KEY_PREFIX or not set(prefix) <= HEX:
            return None, "Pick a contact."
        matches = [c for c in self.mc.contacts.values() if c.get("public_key", "").lower().startswith(prefix)]
        if not matches:
            return None, "That contact isn't on the radio any more."
        if len(matches) > 1:
            return None, "Two contacts on the radio share that key; use your radio for them."
        return matches[0], None

    def _to_contact(self, to, text):
        contact, why = self.find(to)
        if why:
            return why
        prefix = to[2:].lower()
        if contact.get("type") not in MESSAGEABLE:
            kind = TYPE_NAMES.get(contact.get("type"), "that kind of node")
            return f"Only companion radios and room servers can be messaged from here, not a {kind}."
        if len(text) > MAX_REPLY_LEN:
            return f"Too long for one message: {len(text)} characters, at most {MAX_REPLY_LEN}."
        key = contact["public_key"].lower()
        self.conversations.chat_with(key)
        entry = self.conversations.direct_sent(key, text, contact.get("adv_name"), status="sending")
        self.link.in_background(self._direct(key, contact.get("adv_name") or prefix, text, entry))
        return None

    async def _direct(self, key, name, text, entry):
        print(f"[console] message to {key[:KEY_PREFIX]} {name} ({len(text)} chars)", flush=True)
        try:
            delivered = await self.link.send(key, text, what="message")
        except Exception:
            delivered = False
        entry["status"] = "delivered" if delivered else "not delivered"

    # --- favorites

    def favorite(self, to, on):
        """Mark "dm<key prefix>" a favorite on the radio, or not. Returns None
        once it's on its way, or why it can't be."""
        contact, why = self.find(to)
        if why:
            return why
        before = contact.get("flags", 0)
        flags = before | FAVORITE if on else before & ~FAVORITE
        if flags != before:
            contact["flags"] = flags  # shown at once; put back if the radio refuses
            self.link.in_background(self._set_flags(contact, before, flags))
        return None

    async def _set_flags(self, contact, before, flags):
        name = contact.get("adv_name") or contact["public_key"][:KEY_PREFIX]
        what = "a favorite" if flags & FAVORITE else "not a favorite"
        try:
            res = await self.mc.commands.change_contact_flags(contact, flags)
            failed = res is None or res.type == EventType.ERROR
        except Exception:
            failed = True
        if failed:
            contact["flags"] = before
        print(f"[console] {contact['public_key'][:KEY_PREFIX]} {name} {what}"
              f"{': the radio refused it' if failed else ''}", flush=True)
