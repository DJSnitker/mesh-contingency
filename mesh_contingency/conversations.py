"""The radio's conversations since the bot started, for the console: every
channel's messages, and the direct messages people send the node with its
replies and what's sent from the console.

Channel messages arrive as CHANNEL_MSG_RECV events with the channel's slot
and the text as the sender wrote it, "<their name>: <message>"; direct
messages as CONTACT_MSG_RECV with the sender's key prefix. The node's own
channel posts and replies don't come back from the radio, so the bot adds
them as it sends them, with how the sending went ("sending", "sent",
"delivered", "not delivered", or "failed").

Kept in memory only, the newest KEEP of each conversation: a restart forgets
them, and nothing of anyone's messages is written to disk or the log. The
one exception is the [team] channel, which team.TeamLog records; at startup
its conversation is filled back in from that record (restore).
"""

import time
from collections import deque

KEEP = 200  # messages kept per conversation
DIRECT_RADIO = 255  # the path length the radio gives a message that came through no repeater

CLI_REPLY, ROOM_POST = 1, 2  # a direct message's txt_type


def split_sender(text):
    """(sender, message) for a channel message's text; sender is None if it
    doesn't start with "<name>: "."""
    sender, colon, message = text.partition(": ")
    if not colon or not sender.strip():
        return None, text
    return sender, message


def _hops(payload):
    hops = payload.get("path_len")
    return 0 if hops == DIRECT_RADIO else hops


class Conversations:
    def __init__(self, keep=KEEP, node_name="this node"):
        self.keep = keep
        self.node_name = node_name
        self.channel_names = {}  # slot -> the radio's name for it
        self._channels = {}  # slot -> deque of messages, oldest first
        self._direct = {}  # key prefix (12 hex) -> {"name", "messages": deque}
        self.chatting = set()  # key prefixes messaged from the console: what they send that isn't a command is chat

    def _entry(self, sender, text, own, when, payload=None, status=None):
        payload = payload or {}
        return {"time": time.time() if when is None else when, "sender": sender, "text": text, "own": own,
                "hops": None if own else _hops(payload), "snr": None if own else payload.get("SNR"),
                "status": status}

    def _channel(self, slot):
        return self._channels.setdefault(slot, deque(maxlen=self.keep))

    def _contact(self, key, name):
        prefix = key[:12].lower()
        convo = self._direct.setdefault(prefix, {"name": name or prefix, "messages": deque(maxlen=self.keep)})
        if name:
            convo["name"] = name
        return convo

    def channel_heard(self, payload, when=None):
        """Add a CHANNEL_MSG_RECV event's payload."""
        slot = payload.get("channel_idx")
        if not isinstance(slot, int):
            return
        sender, text = split_sender(payload.get("text", ""))
        self._channel(slot).append(self._entry(sender, text, False, when, payload))

    def restore(self, slot, entries):
        """Put back a channel's messages, as TeamLog.recent gives them, ahead
        of any heard since."""
        convo = self._channel(slot)
        kept = list(convo)
        convo.clear()
        convo.extend([*entries, *kept])

    def channel_sent(self, slot, text, when=None, status="sent"):
        """Add a message this node posted to a channel slot; returns it, so
        its status can be changed."""
        entry = self._entry(self.node_name, text, True, when, status=status)
        self._channel(slot).append(entry)
        return entry

    def direct_heard(self, payload, name=None, when=None, author=None):
        """Add a CONTACT_MSG_RECV event's payload, from the contact called
        name; for a room server's post, author is who wrote it. A repeater's
        command-line reply isn't chat, and isn't kept."""
        prefix = payload.get("pubkey_prefix", "")
        if not prefix or payload.get("txt_type") == CLI_REPLY:
            return
        convo = self._contact(prefix, name)
        convo["messages"].append(self._entry(author or convo["name"], payload.get("text", ""), False, when, payload))

    def direct_sent(self, key, text, name=None, when=None, status="sending"):
        """Add a direct message this node sent to the contact with this key;
        returns it, so its status can be changed."""
        entry = self._entry(self.node_name, text, True, when, status=status)
        self._contact(key, name)["messages"].append(entry)
        return entry

    def chat_with(self, key):
        """Mark the contact with this key as chatted with from the console."""
        self.chatting.add(key[:12].lower())

    def is_chatting(self, prefix):
        return prefix[:12].lower() in self.chatting

    def snapshot(self):
        """Everything kept, for the console: {"node", "channels": [{"id",
        "slot", "name", "messages"}], "direct": [{"id", "key", "name",
        "messages"}]}, messages oldest first; channels in slot order (every
        named slot, and any other a message came on), direct conversations
        newest first."""
        slots = sorted(set(self.channel_names) | set(self._channels))
        channels = [{"id": f"ch{slot}", "slot": slot, "name": self.channel_names.get(slot) or f"slot {slot}",
                     "messages": list(self._channels.get(slot, ()))} for slot in slots]
        direct = sorted(self._direct.items(), key=lambda item: -item[1]["messages"][-1]["time"]
                        if item[1]["messages"] else 0)
        return {"node": self.node_name, "channels": channels,
                "direct": [{"id": f"dm{prefix}", "key": prefix, "name": convo["name"],
                            "messages": list(convo["messages"])} for prefix, convo in direct]}
