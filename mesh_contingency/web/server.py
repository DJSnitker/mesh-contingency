"""The console's web server, and the checks every request passes.

Listening on 127.0.0.1 keeps other computers out, but not two things on this
one:

- Web pages in your own browser, which can send requests to 127.0.0.1 and,
  with DNS rebinding, read the answers. So only requests whose Host is
  127.0.0.1:<port> or localhost:<port> are answered. Sending a message,
  marking a favorite, running a command, running the radio, clearing a
  check-in and setting a contact's details are the POSTs,
  and they must come from the console's own page: a JSON body
  (which another site's page can't send here without asking first, and
  isn't answered), and an Origin, if the browser gives one, of the console.
- Other accounts on the computer. So every request needs the key the bot made
  at startup: the first visit brings it in the link (?key=...), which sets a
  cookie (HttpOnly, SameSite=Strict) and is sent on to the same address
  without it. After that the cookie is enough.

It's a few lines of HTTP/1.0 on asyncio streams, so the console needs no
web framework: one request per connection, then it closes.
"""

import asyncio
import contextlib
import hmac
import json
import os
import secrets
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import HOSTS, URL_FILE

COOKIE = "mesh_console"
STATIC = Path(__file__).resolve().parent / "static"
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"), "/mark.svg": ("mark.svg", "image/svg+xml")}
API = "/api/conversations"
SEND = "/api/send"
FAVORITE = "/api/favorite"
COMMAND = "/api/command"
RADIO = "/api/radio"
CLEAR_CHECKIN = "/api/checkins/clear"
PERSON = "/api/person"
BASEMAP = "/api/basemap"
NOT_IN = ("Open the console with mesh-contingency-console, or the link in console.url next to config.toml. "
          "A restart of the bot makes a new link.\n")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
READ_SECONDS = 10
MAX_HEAD = 16 * 1024
MAX_BODY = 4 * 1024  # a message is at most a few hundred bytes of JSON


class ConsoleServer:
    """Serves the page and the conversations (a callable returning a JSON-able
    dict). send(to, text), if given, sends a message from the console: it
    returns None once the message is on its way, or why it can't be sent.
    favorite(to, on), if given, marks or unmarks a contact as a favorite, and
    returns None or why not, the same way. command(name, text), if given,
    starts one of the console's commands (text is what was typed for wx, or
    ""), and answers the same way too. radio(action, params), if given, runs
    the radio (radio_control.RadioControl.do), the same way again.
    clear_checkin(id), if given, forgets one radio's check-in, likewise.
    person(to, first, last, note), if given, sets who is behind a contact
    (people.People.set), likewise.
    basemap(), if given, returns the map as JSON bytes, or None until there
    is one."""

    def __init__(self, port, conversations, data_dir=None, key=None, send=None, favorite=None, command=None,
                 radio=None, clear_checkin=None, basemap=None, person=None):
        self.port = port
        self.conversations = conversations
        self.send = send
        self.favorite = favorite
        self.command = command
        self.radio = radio
        self.clear_checkin = clear_checkin
        self.person = person
        self.basemap = basemap
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.key = key or secrets.token_urlsafe(32)
        self._server = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?key={self.key}"

    async def start(self):
        """Listen, and write console.url (mode 600). Raises OSError if the port is taken."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]  # port 0 in tests: whichever was free
        if self.data_dir is not None:
            path = self.data_dir / URL_FILE
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with open(fd, "w", encoding="utf-8") as f:
                f.write(self.url + "\n")
            os.chmod(path, 0o600)  # an older file kept its mode

    async def stop(self):
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2)
        if self.data_dir is not None:
            with contextlib.suppress(FileNotFoundError):
                (self.data_dir / URL_FILE).unlink()

    async def _serve(self, reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), READ_SECONDS)
            text = head[:MAX_HEAD].decode("latin-1")
            length = _content_length(text)
            if length is None or length > MAX_BODY:
                status, headers, body = self._text(HTTPStatus.REQUEST_ENTITY_TOO_LARGE if length else
                                                   HTTPStatus.BAD_REQUEST, "Bad request.\n")
            else:
                sent = await asyncio.wait_for(reader.readexactly(length), READ_SECONDS) if length else b""
                status, headers, body = self.answer(text, sent)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            writer.close()
            return
        lines = [f"HTTP/1.0 {status.value} {status.phrase}", *(f"{k}: {v}" for k, v in {**HEADERS, **headers,
                 "Content-Length": str(len(body)), "Connection": "close"}.items())]
        method = head.split(b" ", 1)[0]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + (b"" if method == b"HEAD" else body))
        with contextlib.suppress(Exception):
            await writer.drain()
        writer.close()

    def answer(self, head, body=b""):
        """(status, headers, body) for a request's head (request line and
        headers) and the body sent with it."""
        request_line, *header_lines = head.split("\r\n")
        parts = request_line.split(" ")
        if len(parts) != 3:
            return self._text(HTTPStatus.BAD_REQUEST, "Bad request.\n")
        method, target, _ = parts
        headers = {}
        for line in header_lines:
            name, colon, value = line.partition(":")
            if colon:
                headers[name.strip().lower()] = value.strip()
        if headers.get("host") not in {f"{host}:{self.port}" for host in HOSTS}:
            return self._text(HTTPStatus.MISDIRECTED_REQUEST, "Use the link from mesh-contingency-console.\n")
        if method not in ("GET", "HEAD", "POST"):
            return self._text(HTTPStatus.METHOD_NOT_ALLOWED, "Not here.\n")
        url = urlsplit(target)
        key = parse_qs(url.query).get("key", [None])[0]
        if key is not None:
            if not hmac.compare_digest(key, self.key):
                return self._text(HTTPStatus.FORBIDDEN, NOT_IN)
            return HTTPStatus.FOUND, {"Location": url.path or "/", "Set-Cookie":
                                      f"{COOKIE}={self.key}; HttpOnly; SameSite=Strict; Path=/"}, b""
        if not hmac.compare_digest(self._cookie(headers.get("cookie", "")), self.key):
            return self._text(HTTPStatus.FORBIDDEN, NOT_IN)
        if method == "POST":
            return self._post(url.path, headers, body)
        if url.path == API:
            body = json.dumps(self.conversations(), ensure_ascii=False).encode()
            return HTTPStatus.OK, {"Content-Type": "application/json; charset=utf-8"}, body
        if url.path == BASEMAP:
            body = self.basemap() if self.basemap else None
            if body is None:
                return self._text(HTTPStatus.NOT_FOUND, "No map yet.\n")
            return HTTPStatus.OK, {"Content-Type": "application/json; charset=utf-8"}, body
        if url.path in FILES:
            name, kind = FILES[url.path]
            return HTTPStatus.OK, {"Content-Type": kind}, (STATIC / name).read_bytes()
        return self._text(HTTPStatus.NOT_FOUND, "Not found.\n")

    def _post(self, path, headers, body):
        """Send a message: {"to": "ch<slot>" or "dm<key prefix>", "text": ...};
        mark a favorite: {"to": "dm<key prefix>", "favorite": true or false};
        run a command: {"command": "status"}, {"command": "wx", "text": "79601"};
        run the radio: {"action": "reset_path", "params": {"to": "dm<key prefix>"}};
        clear a check-in: {"id": "k<key prefix>"};
        or set who is behind a contact: {"to": "dm<key prefix>", "first", "last", "note"}."""
        # Each field is (name, kind), or (name, kind, default) if it may be left out.
        actions = {SEND: (self.send, (("to", str), ("text", str)), "A message needs a to and a text."),
                   FAVORITE: (self.favorite, (("to", str), ("favorite", bool)),
                              "Say which contact, and favorite true or false."),
                   COMMAND: (self.command, (("command", str), ("text", str, "")), "Say which command."),
                   RADIO: (self.radio, (("action", str), ("params", dict, {})), "Say what to do."),
                   CLEAR_CHECKIN: (self.clear_checkin, (("id", str),), "Say which check-in."),
                   PERSON: (self.person, (("to", str), ("first", str, ""), ("last", str, ""), ("note", str, "")),
                            "Say which contact, and their first name, last name and note.")}
        action, fields, needs = actions.get(path, (None,) * 3)
        if action is None:
            return self._text(HTTPStatus.METHOD_NOT_ALLOWED, "Not here.\n")
        origin = headers.get("origin")
        if origin is not None and origin not in {f"http://{host}:{self.port}" for host in HOSTS}:
            return self._text(HTTPStatus.FORBIDDEN, "Send from the console's own page.\n")
        if headers.get("sec-fetch-site", "same-origin") != "same-origin":
            return self._text(HTTPStatus.FORBIDDEN, "Send from the console's own page.\n")
        if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return self._text(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send JSON.\n")
        try:
            request = json.loads(body)
            if not isinstance(request, dict):
                raise TypeError
            values = [request[field[0]] if len(field) == 2 else request.get(field[0], field[2]) for field in fields]
            if not all(isinstance(value, field[1]) for value, field in zip(values, fields, strict=True)):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return self._json(HTTPStatus.BAD_REQUEST, {"error": needs})
        why = action(*values)
        if why:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": why})
        return self._json(HTTPStatus.ACCEPTED, {"ok": True})

    @staticmethod
    def _json(status, data):
        return status, {"Content-Type": "application/json; charset=utf-8"}, json.dumps(data).encode()

    @staticmethod
    def _cookie(header):
        for part in header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return ""

    @staticmethod
    def _text(status, text):
        return status, {"Content-Type": "text/plain; charset=utf-8"}, text.encode()


def _content_length(head):
    """A request head's Content-Length: 0 if it has none, None if it isn't a number."""
    for line in head.split("\r\n")[1:]:
        name, colon, value = line.partition(":")
        if colon and name.strip().lower() == "content-length":
            value = value.strip()
            return int(value) if value.isdigit() else None
    return 0
