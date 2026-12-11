"""Who is behind each radio: a first name, a last name and a note, kept on
this computer only.

The radio knows a contact by its key and the name it advertises, often a
callsign. The console adds who it is, set from the contact's Actions:

    {"people": {"<12-hex key prefix>": {"first", "last", "note"}}}

in people.json next to config.toml (mode 600). The note is free text: a
role, a phone number, where they're stationed. Nothing here goes on the air
or in the log beyond the fact that a contact's details changed.
"""

from .chat import HEX, KEY_PREFIX

PEOPLE_FILE = "people.json"
MAX_NAME = 40  # characters in a first or last name
MAX_NOTE = 500  # characters in a note


class People:
    def __init__(self, store):
        self.store = store
        if not isinstance(self.store.data.get("people"), dict):
            self.store.data["people"] = {}

    @property
    def people(self):
        return self.store.data["people"]

    def set(self, to, first="", last="", note=""):
        """Set the details of the contact "dm<key prefix>"; all empty forgets
        them. Returns None, or why not."""
        prefix = to[2:].lower() if to.lower().startswith("dm") else ""
        if len(prefix) != KEY_PREFIX or not set(prefix) <= HEX:
            return "Pick a contact."
        first, last = (" ".join(value.split()) for value in (first, last))
        note = "\n".join(line.rstrip() for line in note.strip().splitlines())
        if len(first) > MAX_NAME or len(last) > MAX_NAME:
            return f"A first or last name is at most {MAX_NAME} characters."
        if len(note) > MAX_NOTE:
            return f"A note is at most {MAX_NOTE} characters."
        if first or last or note:
            self.people[prefix] = {"first": first, "last": last, "note": note}
        else:
            self.people.pop(prefix, None)
        self.store.save()
        print(f"[console] details of {prefix} {'saved' if prefix in self.people else 'cleared'}", flush=True)
        return None

    def snapshot(self):
        """{key prefix: {"first", "last", "note"}}, for the console."""
        return {prefix: {"first": person.get("first", ""), "last": person.get("last", ""),
                         "note": person.get("note", "")}
                for prefix, person in self.people.items() if isinstance(person, dict)}
