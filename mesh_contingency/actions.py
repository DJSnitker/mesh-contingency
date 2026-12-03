"""The console's admin buttons: advert, status and testalert, run on the node
from its own computer.

The page sends {"command": "advert"}; the command runs as it would for an
admin's direct message (the same code, the same timeout), in the background,
and its reply is shown on the page instead of sent over the mesh. Only the
commands config.toml turns on are offered. Whoever has the console has the
node's computer, so admin rights and rate limits don't apply; one run of each
command at a time does.

The newest KEEP runs are kept in memory, like the conversations. The log says
which command ran, never its reply, as for direct messages.
"""

import itertools
import time

from mesh_commands import Sender
from mesh_commands.running import run_command

BUTTONS = ("advert", "status", "testalert")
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
        "command", "status" ("running", "done" or "failed"), "messages",
        "time"}."""
        return {"available": self.available(), "runs": [dict(run) for run in reversed(self.runs)]}

    def run(self, name):
        """Start running the command name. Returns None once it's started, or
        why it can't be."""
        if name not in self.available():
            return "That command isn't turned on for this node."
        if any(run["command"] == name and run["status"] == "running" for run in self.runs):
            return f"{name} is already running."
        entry = {"id": next(self._ids), "command": name, "status": "running", "messages": [], "time": time.time()}
        self.runs = [*self.runs, entry][-KEEP:]
        self.link.in_background(self._run(entry))
        return None

    async def _run(self, entry):
        print(f"[console] {entry['command']}", flush=True)
        try:
            answer = await run_command(self.commands[entry["command"]], "", CONSOLE)
        except Exception as e:  # run_command catches the command's own errors
            entry.update(status="failed", messages=[f"{entry['command']}: failed ({type(e).__name__})"])
            return
        entry.update(status="done" if answer.ok else "failed", messages=answer.messages)
