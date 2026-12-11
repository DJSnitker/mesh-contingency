"""shutdown confirm: stop the bot, as `systemctl --user stop` would.

Nothing sent over the mesh can start it again, so `shutdown` alone only says
what it would do. It takes the word confirm, not the same message twice,
since a radio that misses the ack sends its message again. The bot exits
without an error, so the service manager leaves it stopped until it's
started by hand or the computer reboots.

The radio holds what it receives while the bot is down, so a shutdown sent
twice (or to a bot already stopped) comes in as soon as the bot starts, and
would stop it again: none is taken in the first STARTUP_SECONDS.

Admins only, whatever its permission in the config.
"""

import asyncio

from mesh_commands import Command, CommandError

# Seconds after the bot starts listening when shutdown isn't taken.
STARTUP_SECONDS = 60


class ShutdownCommand(Command):
    args = "confirm"
    summary = "Stop the bot; it must be started again at its computer"

    async def execute(self, text, sender):
        if sender.public_key is None or not self.ctx.roles.is_admin(sender.public_key):
            raise CommandError(f"{self.name}: admins only")
        word = text.strip().lower()
        if not word:
            return (f"{self.name}: stops alerts and replies until the bot is started at its computer. "
                    f"To do it: {self.usage}")
        if word != "confirm":
            raise CommandError(f"usage: {self.usage}")
        state = self.ctx.extras["state"]
        if state.stop is None or asyncio.get_running_loop().time() - state.listening_since < STARTUP_SECONDS:
            raise CommandError(f"{self.name}: not stopping, the bot just started; send it again in a minute")
        # The bot sends the reply itself, and stops once it's out.
        state.stop(sender.public_key, f"{self.name}: stopping. No alerts until the bot is started at its computer")
        return None
