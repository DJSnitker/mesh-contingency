"""internet [reset]: is the node's internet up, and try to fix it.

`internet` checks now. `internet reset` takes the connection down and brings
it back up, which can take a few minutes, so it's answered straight away and
the result follows as another message. See ../internet.py.

Admins only, whatever its permission in the config.
"""

import asyncio

from mesh_commands import Command, CommandError

from ..internet import reset_problem


class InternetCommand(Command):
    args = "[reset]"
    summary = "Check the node's internet (reset: take it down and back up)"

    async def start(self):
        problem = await asyncio.to_thread(reset_problem)
        if problem:
            raise CommandError(f"{self.name} reset won't work: {problem}")
        return None

    async def execute(self, text, sender):
        if sender.public_key is None or not self.ctx.roles.is_admin(sender.public_key):
            raise CommandError(f"{self.name}: admins only")
        word = text.strip().lower()
        watcher = self.ctx.extras["state"].internet
        if word == "reset":
            if not watcher.start_reset(sender.public_key):
                raise CommandError(f"{self.name}: already resetting; the result follows when it's done")
            return f"{self.name}: taking the connection down and back up; the result follows in a few minutes"
        if word:
            raise CommandError(f"usage: {self.usage}")
        if watcher.resetting:
            return f"{self.name}: being reset now"
        now = await watcher.now()
        return f"{self.name}: {now}" + (f". To try to fix it: {self.name} reset" if now != "up" else "")
