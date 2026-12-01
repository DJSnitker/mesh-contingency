"""The console's web server, and the checks every request passes.

Listening on 127.0.0.1 keeps other computers out, but not two things on this
one:

- Web pages in your own browser, which can send requests to 127.0.0.1 and,
  with DNS rebinding, read the answers. So only requests whose Host is
  127.0.0.1:<port> or localhost:<port> are answered, and only GET and HEAD.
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
         "/app.css": ("app.css", "text/css; charset=utf-8")}
API = "/api/conversations"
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


class ConsoleServer:
    """Serves the page and the conversations (a callable returning a JSON-able dict)."""

    def __init__(self, port, conversations, data_dir=None, key=None):
        self.port = port
        self.conversations = conversations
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
            status, headers, body = self.answer(head[:MAX_HEAD].decode("latin-1"))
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

    def answer(self, head):
        """(status, headers, body) for a request's head (request line and headers)."""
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
        if method not in ("GET", "HEAD"):
            return self._text(HTTPStatus.METHOD_NOT_ALLOWED, "The console only reads.\n")
        url = urlsplit(target)
        key = parse_qs(url.query).get("key", [None])[0]
        if key is not None:
            if not hmac.compare_digest(key, self.key):
                return self._text(HTTPStatus.FORBIDDEN, NOT_IN)
            return HTTPStatus.FOUND, {"Location": url.path or "/", "Set-Cookie":
                                      f"{COOKIE}={self.key}; HttpOnly; SameSite=Strict; Path=/"}, b""
        if not hmac.compare_digest(self._cookie(headers.get("cookie", "")), self.key):
            return self._text(HTTPStatus.FORBIDDEN, NOT_IN)
        if url.path == API:
            body = json.dumps(self.conversations(), ensure_ascii=False).encode()
            return HTTPStatus.OK, {"Content-Type": "application/json; charset=utf-8"}, body
        if url.path in FILES:
            name, kind = FILES[url.path]
            return HTTPStatus.OK, {"Content-Type": kind}, (STATIC / name).read_bytes()
        return self._text(HTTPStatus.NOT_FOUND, "Not found.\n")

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
