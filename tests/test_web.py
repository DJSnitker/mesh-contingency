import asyncio
import contextlib
import io
import json
import socket
import stat
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from mesh_contingency.web import ConsoleSettings, launch, load_console
from mesh_contingency.web.server import COOKIE, ConsoleServer

KEY = "k" * 43


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LoadConsoleTest(unittest.TestCase):
    def test_off_unless_enabled(self):
        self.assertEqual(load_console({}), ConsoleSettings(False, 8737))
        self.assertEqual(load_console({"console": {"enabled": True, "port": 9000}}), ConsoleSettings(True, 9000))

    def test_old_remote_settings_are_left_alone(self):
        self.assertEqual(load_console({"console": {"enabled": True, "remote": True, "cert": "x"}}),
                         ConsoleSettings(True, 8737))

    def test_mistakes(self):
        for section, error in (({"enabled": "yes"}, "enabled must be true or false"),
                               ({"port": 80}, "port must be a whole number from 1024"),
                               ({"port": True}, "port must be"),
                               ({"colour": "red"}, "may only set enabled, port, not colour")):
            with self.assertRaisesRegex(SystemExit, error):
                load_console({"console": section})


class AnswerTest(unittest.TestCase):
    def setUp(self):
        self.server = ConsoleServer(8737, lambda: {"node": "Node", "channels": [], "direct": []}, key=KEY)

    def ask(self, target="/", host="127.0.0.1:8737", method="GET", cookie=None):
        head = f"{method} {target} HTTP/1.1\r\nHost: {host}\r\n"
        if cookie:
            head += f"Cookie: other=1; {COOKIE}={cookie}\r\n"
        return self.server.answer(head + "\r\n")

    def test_the_key_sets_the_cookie_and_moves_on(self):
        status, headers, _ = self.ask(f"/?key={KEY}")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/")
        self.assertEqual(headers["Set-Cookie"], f"{COOKIE}={KEY}; HttpOnly; SameSite=Strict; Path=/")

    def test_with_the_cookie(self):
        status, headers, body = self.ask(cookie=KEY)
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn(b"<script src=\"/app.js\"", body)
        for path in ("/app.js", "/app.css"):
            self.assertEqual(self.ask(path, cookie=KEY)[0], 200)
        status, headers, body = self.ask("/api/conversations", host="localhost:8737", cookie=KEY)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"node": "Node", "channels": [], "direct": []})
        self.assertEqual(self.ask("/nothing", cookie=KEY)[0], 404)

    def test_refused(self):
        self.assertEqual(self.ask("/?key=wrong")[0], 403)
        self.assertEqual(self.ask()[0], 403)
        self.assertEqual(self.ask(cookie="wrong")[0], 403)
        self.assertEqual(self.ask("/api/conversations")[0], 403)
        # Another Host (DNS rebinding) or port, even with the key.
        for host in ("evil.example:8737", "127.0.0.1:9999", "127.0.0.1"):
            self.assertEqual(self.ask(cookie=KEY, host=host)[0], 421)
        self.assertEqual(self.ask(method="POST", cookie=KEY)[0], 405)
        self.assertEqual(self.server.answer("nonsense\r\n\r\n")[0], 400)


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def test_serves_and_writes_console_url(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "console.url").write_text("old")
        (folder / "console.url").chmod(0o644)
        server = ConsoleServer(free_port(), lambda: {"node": "Node", "channels": [], "direct": []}, folder)
        await server.start()
        url_file = folder / "console.url"
        self.assertEqual(url_file.read_text(), server.url + "\n")
        self.assertEqual(stat.S_IMODE(url_file.stat().st_mode), 0o600)

        def fetch():
            opener = urllib.request.build_opener(launch.NoRedirect)
            try:
                opener.open(server.url, timeout=5)
            except urllib.error.HTTPError as e:
                cookie = e.headers["Set-Cookie"].split(";")[0]
                e.close()
            req = urllib.request.Request(server.url.split("?")[0] + "api/conversations", headers={"Cookie": cookie})
            with urllib.request.urlopen(req, timeout=5) as res:
                return json.load(res), res.headers["Content-Security-Policy"]

        data, csp = await asyncio.to_thread(fetch)
        self.assertEqual(data["node"], "Node")
        self.assertIn("default-src 'none'", csp)
        await server.stop()
        self.assertFalse(url_file.exists())

    async def test_a_slow_client_is_dropped(self):
        server = ConsoleServer(free_port(), dict)
        await server.start()
        self.addAsyncCleanup(server.stop)
        with mock.patch("mesh_contingency.web.server.READ_SECONDS", 0.05):
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write(b"GET / HTTP/1.1\r\n")  # never finishes its headers
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        writer.close()


class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.folder / "config.toml"
        self.config.write_text("[console]\nenabled = true\n")

    def launch(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            launch.main(["-c", str(self.config), *args])
        return out.getvalue()

    def test_console_off(self):
        self.config.write_text("")
        with self.assertRaisesRegex(SystemExit, r"The console is off: add \[console\] enabled = true"):
            self.launch()

    def test_bot_not_running(self):
        with self.assertRaisesRegex(SystemExit, "console.url: the bot isn't running"):
            self.launch()
        (self.folder / "console.url").write_text("http://example.com/\n")
        with self.assertRaisesRegex(SystemExit, "doesn't hold a console link"):
            self.launch()
        (self.folder / "console.url").write_text(f"http://127.0.0.1:{free_port()}/?key={KEY}\n")
        with self.assertRaisesRegex(SystemExit, "Nothing answers at"):
            self.launch()


class LaunchAgainstServerTest(unittest.IsolatedAsyncioTestCase):
    async def test_opens_the_link(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = folder / "config.toml"
        config.write_text("[console]\nenabled = true\n")
        server = ConsoleServer(free_port(), dict, folder)
        await server.start()
        self.addAsyncCleanup(server.stop)

        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                launch.main(["-c", str(config), *args])
            return out.getvalue()

        with mock.patch("webbrowser.open", return_value=True) as browser:
            out = await asyncio.to_thread(run)
        browser.assert_called_once_with(server.url)
        self.assertIn(f"Opened the console in your browser (http://127.0.0.1:{server.port}/)", out)
        self.assertEqual(await asyncio.to_thread(run, "--print"), server.url + "\n")

        (folder / "console.url").write_text(f"http://127.0.0.1:{server.port}/?key=stale\n")
        with self.assertRaisesRegex(SystemExit, "didn't take the key"):
            await asyncio.to_thread(run)


if __name__ == "__main__":
    unittest.main()
