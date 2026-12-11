"""meshup, meshdown and meshlog: start the bot's systemd user service, stop
it, and watch its log.

The service holds the radio's USB port while it runs, so meshdown also frees
the radio for the MeshCore app, and meshup takes it back.
"""

import argparse
import os
import subprocess

SERVICE = "mesh-contingency"


def _systemctl(action):
    """Exit as `systemctl --user <action>` does, if it fails; it says why."""
    try:
        code = subprocess.call(["systemctl", "--user", action, SERVICE])
    except FileNotFoundError:
        raise SystemExit("There's no systemctl here: the bot runs as a service only on Linux with systemd.") from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    if code:
        raise SystemExit(code)


def _parse(prog, description, argv):
    argparse.ArgumentParser(prog=prog, description=description).parse_args(argv)


def up(argv=None):
    """Entry point for meshup."""
    _parse("meshup", "Start the bot's service. Close the MeshCore app's USB connection to the radio first.", argv)
    _systemctl("start")
    print("Started. It's ready when meshlog shows: Listening for direct messages")


def down(argv=None):
    """Entry point for meshdown."""
    _parse("meshdown", "Stop the bot's service, freeing the radio for the MeshCore app. It stays stopped until meshup "
                       "or a reboot.", argv)
    _systemctl("stop")
    print("Stopped; the radio is free. No alerts are posted until meshup.")


def log(argv=None):
    """Entry point for meshlog."""
    _parse("meshlog", "Watch the bot's log (Ctrl+C to quit).", argv)
    # journalctl takes this process over, so Ctrl+C is its own.
    try:
        os.execvp("journalctl", ["journalctl", "--user", "-u", SERVICE, "-f", "-o", "cat"])
    except FileNotFoundError:
        raise SystemExit("There's no journalctl here: the bot runs as a service only on Linux with systemd.") from None
