"""The console's command buttons: advert (flood or zero-hop), status and
testalert, and wx for a place you type, run on the node from its own
computer; and the list of what the console ran, which radio_control's
actions share.

The page sends {"command": "advert"}, or {"command": "wx", "text": "79601"};
the command runs as it would for an admin's direct message (the same code,
the same timeout), in the background, and its reply is shown on the page
instead of sent over the mesh. Only the commands config.toml turns on are
offered. Whoever has the console has the node's computer, so admin rights and
rate limits don't apply; one run of each thing at a time does.

The newest KEEP runs are kept in memory, like the conversations. The log says
which command ran, never what was typed for it or its reply, as for direct
messages.
"""

import itertools
import time

from mesh_commands import Sender
from mesh_commands.running import run_command

BUTTONS = ("advert", "status", "testalert", "wx")
TITLES = {"advert": "Advert", "status": "Status", "testalert": "Test alert", "wx": "Weather"}
NEEDS_TEXT = {"wx": "Type a zipcode or a county and state."}  # commands that take what's typed
TAKES = {"advert": ("", "zero")}  # what the others may be given; anything else is dropped
MAX_TEXT = 80
KEEP = 10
CONSOLE = Sender(name="the console", public_key=None)


class ConsoleActions:
    def __init__(self, commands, link):
        self.commands = commands  # {name: Command}, as Registry.build returns
        self.link = link
        self.runs = []  # newest last
        self._ids = itertools.count(1)

    def available(self):
        return [name for name in BUTTONS if name in self.commands and self.commands[name].enabled]

    def snapshot(self):
        """The buttons to show and the latest runs, newest first: {"id",
        "key", "title", "status" ("running", "done" or "failed"),
        "messages", "time"}."""
        return {"available": self.available(), "runs": [dict(run) for run in reversed(self.runs)]}

    def start(self, key, title, work):
        """Run work (a coroutine function returning (ok, [lines])) in the
        background, shown as title. Returns None once it's started, or why
        not: something with the same key is still running."""
        if any(run["key"] == key and run["status"] == "running" for run in self.runs):
            return f"{title} is already running."
        entry = {"id": next(self._ids), "key": key, "title": title, "status": "running", "messages": [],
                 "time": time.time()}
        self.runs = [*self.runs, entry][-KEEP:]
        self.link.in_background(self._run(entry, work))
        return None

    async def _run(self, entry, work):
        try:
            ok, messages = await work()
        except Exception as e:  # work says why itself when it can
            ok, messages = False, [f"{entry['title']}: failed ({e or type(e).__name__})"]
        entry.update(status="done" if ok else "failed", messages=list(messages))

    def run(self, name, text=""):
        """Start running the command name, with text for one that takes it.
        Returns None once it's started, or why it can't be."""
        if name not in self.available():
            return "That command isn't turned on for this node."
        text = " ".join(text.split())
        if name in NEEDS_TEXT:
            if not text:
                return NEEDS_TEXT[name]
            if len(text) > MAX_TEXT:
                return f"That's too long: at most {MAX_TEXT} characters."
        elif text.lower() not in TAKES.get(name, ("",)):
            text = ""
        title = TITLES[name] + (" (zero-hop)" if name == "advert" and text else f" for {text}" if text else "")

        async def work():
            print(f"[console] {name}", flush=True)
            answer = await run_command(self.commands[name], text.lower() if name == "advert" else text, CONSOLE)
            return answer.ok, answer.messages

        return self.start(f"command:{name}", title, work)
