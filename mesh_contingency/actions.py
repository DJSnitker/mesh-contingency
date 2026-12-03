"""The console's command buttons: advert, status and testalert, and wx for a
place you type, run on the node from its own computer.

The page sends {"command": "advert"}, or {"command": "wx", "text": "79601"};
the command runs as it would for an
admin's direct message (the same code, the same timeout), in the background,
and its reply is shown on the page instead of sent over the mesh. Only the
commands config.toml turns on are offered. Whoever has the console has the
node's computer, so admin rights and rate limits don't apply; one run of each
command at a time does.

The newest KEEP runs are kept in memory, like the conversations. The log says
which command ran, never what was typed for it or its reply, as for direct
messages.
"""

import itertools
import time

from mesh_commands import Sender
from mesh_commands.running import run_command

BUTTONS = ("advert", "status", "testalert", "wx")
NEEDS_TEXT = {"wx": "Type a zipcode or a county and state."}  # commands that take what's typed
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
        "command", "text" (what was typed for it), "status" ("running", "done" or "failed"), "messages",
        "time"}."""
        return {"available": self.available(), "runs": [dict(run) for run in reversed(self.runs)]}

    def run(self, name, text=""):
        """Start running the command name, with text for one that takes it
        (wx). Returns None once it's started, or why it can't be."""
        if name not in self.available():
            return "That command isn't turned on for this node."
        text = " ".join(text.split()) if name in NEEDS_TEXT else ""
        if name in NEEDS_TEXT and not text:
            return NEEDS_TEXT[name]
        if len(text) > MAX_TEXT:
            return f"That's too long: at most {MAX_TEXT} characters."
        if any(run["command"] == name and run["status"] == "running" for run in self.runs):
            return f"{name} is already running."
        entry = {"id": next(self._ids), "command": name, "text": text, "status": "running", "messages": [],
                 "time": time.time()}
        self.runs = [*self.runs, entry][-KEEP:]
        self.link.in_background(self._run(entry, text))
        return None

    async def _run(self, entry, text):
        print(f"[console] {entry['command']}", flush=True)
        try:
            answer = await run_command(self.commands[entry["command"]], text, CONSOLE)
        except Exception as e:  # run_command catches the command's own errors
            entry.update(status="failed", messages=[f"{entry['command']}: failed ({type(e).__name__})"])
            return
        entry.update(status="done" if answer.ok else "failed", messages=answer.messages)
