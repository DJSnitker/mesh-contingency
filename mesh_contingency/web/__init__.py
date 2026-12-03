"""The console: the radio's conversations and contacts in a browser on the
bot's own computer, which can message them as the node.

[console] in config.toml (off unless enabled = true):

    [console]
    enabled = true
    port = 8737     # 127.0.0.1 only

The server runs inside the bot, as one more task, and answers only on
127.0.0.1. Each start makes a new key; the link with it is written to
console.url next to config.toml (readable only by this account).
mesh-contingency-console opens it (launch.py). See server.py for how
requests are checked, and conversations.py for what is kept.
"""

from dataclasses import dataclass

CONSOLE_KEYS = {"enabled", "port"}
# Settings the console had before 1.0 (the remote console and its HTTPS).
OLD_CONSOLE_KEYS = ("host", "remote", "remote_port", "cert", "key")
DEFAULT_PORT = 8737
HOSTS = ("127.0.0.1", "localhost")
# The link to open, with its key, beside config.toml.
URL_FILE = "console.url"


@dataclass(frozen=True)
class ConsoleSettings:
    enabled: bool = False
    port: int = DEFAULT_PORT


def load_console(config):
    """ConsoleSettings from [console] in config.toml. Exits on a mistake;
    the settings of the old remote console are left to retired_settings."""
    section = config.get("console", {})
    if not isinstance(section, dict):
        raise SystemExit("[console] must be a table, e.g. [console] enabled = true.")
    unknown = set(section) - CONSOLE_KEYS - set(OLD_CONSOLE_KEYS)
    if unknown:
        raise SystemExit(f"[console] may only set {', '.join(sorted(CONSOLE_KEYS))}, not "
                         f"{', '.join(sorted(unknown))}.")
    enabled = section.get("enabled", False)
    if not isinstance(enabled, bool):
        raise SystemExit("[console] enabled must be true or false.")
    port = section.get("port", DEFAULT_PORT)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise SystemExit("[console] port must be a whole number from 1024 to 65535.")
    return ConsoleSettings(enabled, port)
