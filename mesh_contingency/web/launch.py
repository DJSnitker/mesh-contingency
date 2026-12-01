"""mesh-contingency-console: open the console in a browser on this computer,
with the link the running bot wrote to console.url.

It checks the bot answers that link first, so a stopped bot or an old link
says so here rather than in the browser. --print shows the link instead of
opening it.
"""

import argparse
import re
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from ..bot import DEFAULT_CONFIG
from ..config import load_config
from . import URL_FILE, load_console

# What the bot writes: its own address, and a key (secrets.token_urlsafe).
URL_RE = re.compile(r"http://127\.0\.0\.1:(\d+)/\?key=[A-Za-z0-9_-]+")
CHECK_SECONDS = 5
SERVICE_HELP = "check with: systemctl --user status mesh-contingency"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Report a redirect rather than follow it: the link answers with one."""

    def redirect_request(self, *args, **kwargs):
        return None


def read_url(config_path):
    """The link in console.url next to config_path. Exits saying why if there
    is none, or it isn't one the bot writes."""
    path = Path(config_path).resolve().parent / URL_FILE
    try:
        url = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise SystemExit(f"No {path}: the bot isn't running; {SERVICE_HELP}.") from None
    except OSError as e:
        raise SystemExit(f"Can't read {path}: {e.strerror or e}.") from None
    if not URL_RE.fullmatch(url):
        raise SystemExit(f"{path} doesn't hold a console link; restart the bot to write a new one.")
    return url


def check(url):
    """Exit saying why if the bot doesn't answer the link: it answers a good
    key by sending the browser on, with its cookie."""
    address = url.split("?", 1)[0]
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=CHECK_SECONDS) as response:
            status = response.status
    except urllib.error.HTTPError as e:
        status = e.code
        e.close()
    except (urllib.error.URLError, OSError):
        raise SystemExit(f"Nothing answers at {address}: the bot isn't running (console.url is left from an "
                         f"earlier start); {SERVICE_HELP}.") from None
    if status != 302:
        raise SystemExit(f"The bot at {address} didn't take the key in console.url; restart the bot to write a "
                         "new one.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mesh-contingency-console",
                                     description="Open the console (the radio's conversations) in a browser on "
                                                 "this computer.")
    parser.add_argument("-c", "--config", type=Path, default=DEFAULT_CONFIG,
                        help=f"the bot's config file (default: {DEFAULT_CONFIG})")
    parser.add_argument("--print", action="store_true", help="print the link instead of opening it")
    args = parser.parse_args(argv)
    if not load_console(load_config(args.config)).enabled:
        raise SystemExit(f"The console is off: add [console] enabled = true to {args.config.resolve()}, then "
                         "restart the bot (systemctl --user restart mesh-contingency).")
    url = read_url(args.config)
    check(url)
    if args.print or not webbrowser.open(url):
        print(url if args.print else f"Couldn't open a browser; open this link on this computer:\n{url}")
        return
    print(f"Opened the console in your browser ({url.split('?', 1)[0]}).")


def run():
    main()
