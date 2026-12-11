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
from mesh_contingency.web import server as server_module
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
        self.assertEqual(self.ask(method="POST", cookie=KEY)[0], 405)  # nothing to send with
        self.assertEqual(self.ask(method="PUT", cookie=KEY)[0], 405)
        self.assertEqual(self.server.answer("nonsense\r\n\r\n")[0], 400)


class SendTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.why = None

        def send(to, text):
            self.sent.append((to, text))
            return self.why

        def favorite(to, on):
            self.favorites.append((to, on))
            return self.why

        def command(name, text):
            self.commands.append((name, text))
            return self.why

        def radio(action, params):
            self.radio_calls.append((action, params))
            return self.why

        def clear_checkin(radio_id):
            self.cleared.append(radio_id)
            return self.why

        self.favorites = []
        self.commands = []
        self.radio_calls = []
        self.cleared = []
        self.server = ConsoleServer(8737, lambda: {}, key=KEY, send=send, favorite=favorite, command=command,
                                    radio=radio, clear_checkin=clear_checkin,
                                    person=lambda *details: self.people.append(details) or self.why)
        self.people = []

    def post(self, body=b'{"to": "ch0", "text": "hi"}', path="/api/send", cookie=KEY,
             kind="application/json", origin="http://127.0.0.1:8737", site="same-origin"):
        head = f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:8737\r\nContent-Length: {len(body)}\r\n"
        for name, value in (("Cookie", cookie and f"{COOKIE}={cookie}"), ("Content-Type", kind),
                            ("Origin", origin), ("Sec-Fetch-Site", site)):
            if value:
                head += f"{name}: {value}\r\n"
        status, _, answer = self.server.answer(head + "\r\n", body)
        return status, answer

    def test_sends(self):
        status, answer = self.post()
        self.assertEqual((status, json.loads(answer)), (202, {"ok": True}))
        self.assertEqual(self.sent, [("ch0", "hi")])
        # Without an Origin or Sec-Fetch-Site (an older browser), and from localhost.
        self.assertEqual(self.post(origin=None, site=None)[0], 202)
        self.assertEqual(self.post(origin="http://localhost:8737")[0], 202)
        self.assertEqual(self.post(kind="application/json; charset=utf-8")[0], 202)

    def test_why_not(self):
        self.why = "Type a message first."
        status, answer = self.post()
        self.assertEqual((status, json.loads(answer)), (400, {"error": "Type a message first."}))

    def test_refused(self):
        for case, expected in (
                ({"cookie": None}, 403),
                ({"cookie": "wrong"}, 403),
                ({"origin": "https://evil.example"}, 403),
                ({"origin": "http://127.0.0.1:9999"}, 403),
                ({"site": "cross-site"}, 403),
                ({"site": "same-site"}, 403),
                ({"kind": "text/plain"}, 415),  # a form or a simple request from another page
                ({"kind": None}, 415),
                ({"path": "/api/conversations"}, 405),
                ({"body": b"not json"}, 400),
                ({"body": b'{"to": "ch0"}'}, 400),
                ({"body": b'{"to": 1, "text": "hi"}'}, 400),
                ({"body": b"[]"}, 400)):
            with self.subTest(case):
                self.assertEqual(self.post(**case)[0], expected)
        self.assertEqual(self.sent, [])

    def test_favorite(self):
        status, answer = self.post(b'{"to": "dmd0d0d0d0d0d0", "favorite": true}', path="/api/favorite")
        self.assertEqual((status, json.loads(answer)), (202, {"ok": True}))
        self.assertEqual(self.favorites, [("dmd0d0d0d0d0d0", True)])
        for body in (b'{"to": "dmd0d0d0d0d0d0", "favorite": 1}', b'{"to": "dmd0d0d0d0d0d0"}',
                     b'{"to": "ch0", "text": "hi"}'):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, path="/api/favorite")[0], 400)
        self.assertEqual(self.post(b'{"to": "x", "favorite": true}', path="/api/favorite",
                                   origin="https://evil.example")[0], 403)
        self.assertEqual(self.post(b'{"to": "x", "favorite": true}', path="/api/favorite", kind="text/plain")[0], 415)
        self.why = "Pick a contact."
        status, answer = self.post(b'{"to": "ch0", "favorite": false}', path="/api/favorite")
        self.assertEqual((status, json.loads(answer)), (400, {"error": "Pick a contact."}))
        self.assertEqual(self.sent, [])

    def test_command(self):
        status, answer = self.post(b'{"command": "status"}', path="/api/command")
        self.assertEqual((status, json.loads(answer)), (202, {"ok": True}))
        self.assertEqual(self.commands, [("status", "")])
        self.assertEqual(self.post(b'{"command": "wx", "text": "79601"}', path="/api/command")[0], 202)
        self.assertEqual(self.commands[-1], ("wx", "79601"))
        for body in (b'{"command": 1}', b'{}', b'{"to": "ch0", "text": "hi"}', b"[]",
                     b'{"command": "wx", "text": 79601}'):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, path="/api/command")[0], 400)
        for case, expected in (({"origin": "https://evil.example"}, 403), ({"site": "cross-site"}, 403),
                               ({"kind": "text/plain"}, 415), ({"cookie": None}, 403)):
            with self.subTest(case):
                self.assertEqual(self.post(b'{"command": "advert"}', path="/api/command", **case)[0], expected)
        self.why = "That command isn't turned on for this node."
        status, answer = self.post(b'{"command": "advert"}', path="/api/command")
        self.assertEqual((status, json.loads(answer)), (400, {"error": "That command isn't turned on for this node."}))
        self.assertEqual(self.commands[-1], ("advert", ""))
        self.assertEqual(self.sent, [])

    def test_radio(self):
        body = b'{"action": "reset_path", "params": {"to": "dmd0d0d0d0d0d0"}}'
        self.assertEqual(self.post(body, path="/api/radio")[0], 202)
        self.assertEqual(self.post(b'{"action": "stats"}', path="/api/radio")[0], 202)
        self.assertEqual(self.radio_calls, [("reset_path", {"to": "dmd0d0d0d0d0d0"}), ("stats", {})])
        for body in (b'{"action": 1}', b'{"params": {}}', b'{"action": "stats", "params": []}'):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, path="/api/radio")[0], 400)
        self.assertEqual(self.post(b'{"action": "reboot"}', path="/api/radio", origin="https://evil.example")[0], 403)
        self.assertEqual(self.post(b'{"action": "reboot"}', path="/api/radio", site="cross-site")[0], 403)
        self.assertEqual(self.post(b'{"action": "reboot"}', path="/api/radio", kind="text/plain")[0], 415)
        self.why = "The console can't do that."
        status, answer = self.post(b'{"action": "factory_reset"}', path="/api/radio")
        self.assertEqual((status, json.loads(answer)), (400, {"error": "The console can't do that."}))
        self.assertEqual(len(self.radio_calls), 3)

    def test_clear_a_checkin(self):
        status, answer = self.post(b'{"id": "kd0d0d0d0d0d0"}', path="/api/checkins/clear")
        self.assertEqual((status, json.loads(answer)), (202, {"ok": True}))
        self.assertEqual(self.cleared, ["kd0d0d0d0d0d0"])
        for body in (b'{"id": 1}', b'{}', b"[]"):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, path="/api/checkins/clear")[0], 400)
        for case, expected in (({"origin": "https://evil.example"}, 403), ({"site": "cross-site"}, 403),
                               ({"kind": "text/plain"}, 415), ({"cookie": None}, 403)):
            with self.subTest(case):
                self.assertEqual(self.post(b'{"id": "nDana"}', path="/api/checkins/clear", **case)[0], expected)
        self.why = "That check-in was already cleared."
        status, answer = self.post(b'{"id": "nDana"}', path="/api/checkins/clear")
        self.assertEqual((status, json.loads(answer)), (400, {"error": "That check-in was already cleared."}))
        self.assertEqual(self.cleared, ["kd0d0d0d0d0d0", "nDana"])

    def test_a_contacts_details(self):
        body = b'{"to": "dmd0d0d0d0d0d0", "first": "Dana", "last": "Reyes", "note": "Shelter lead"}'
        self.assertEqual(self.post(body, path="/api/person")[0], 202)
        self.assertEqual(self.post(b'{"to": "dmd0d0d0d0d0d0"}', path="/api/person")[0], 202)  # all cleared
        self.assertEqual(self.people, [("dmd0d0d0d0d0d0", "Dana", "Reyes", "Shelter lead"),
                                       ("dmd0d0d0d0d0d0", "", "", "")])
        for body in (b'{"first": "Dana"}', b'{"to": "dm1", "note": 2}'):
            with self.subTest(body=body):
                self.assertEqual(self.post(body, path="/api/person")[0], 400)
        self.assertEqual(self.post(b'{"to": "dmd0d0d0d0d0d0"}', path="/api/person", site="cross-site")[0], 403)

    def test_the_map(self):
        def get(server, cookie=KEY):
            head = "GET /api/basemap HTTP/1.1\r\nHost: 127.0.0.1:8737\r\n"
            if cookie:
                head += f"Cookie: {COOKIE}={cookie}\r\n"
            return server.answer(head + "\r\n")

        body = [None]
        server = ConsoleServer(8737, lambda: {}, key=KEY, basemap=lambda: body[0])
        self.assertEqual(get(server)[0], 404)  # not built yet
        body[0] = b'{"towns": []}'
        status, headers, answer = get(server)
        self.assertEqual((status, headers["Content-Type"], answer),
                         (200, "application/json; charset=utf-8", b'{"towns": []}'))
        self.assertEqual(get(server, cookie=None)[0], 403)
        self.assertEqual(get(ConsoleServer(8737, lambda: {}, key=KEY))[0], 404)

    def test_read_only_without_send(self):
        server = ConsoleServer(8737, lambda: {}, key=KEY)
        head = (f"POST /api/send HTTP/1.1\r\nHost: 127.0.0.1:8737\r\nCookie: {COOKIE}={KEY}\r\n"
                "Content-Type: application/json\r\n\r\n")
        self.assertEqual(server.answer(head, b'{"to": "ch0", "text": "hi"}')[0], 405)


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

    async def test_a_message_through_the_socket(self):
        sent = []
        server = ConsoleServer(free_port(), lambda: {}, key=KEY, send=lambda to, text: sent.append((to, text)))
        await server.start()
        self.addAsyncCleanup(server.stop)

        async def post(body, length=None):
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write((f"POST /api/send HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n"
                          f"Cookie: {COOKIE}={KEY}\r\nContent-Type: application/json\r\n"
                          f"Content-Length: {len(body) if length is None else length}\r\n\r\n").encode() + body)
            await writer.drain()
            answer = await reader.read()
            writer.close()
            return answer.split(b" ", 2)[1]

        self.assertEqual(await post('{"to": "dmd0d0d0d0d0d0", "text": "Héllo"}'.encode()), b"202")
        self.assertEqual(sent, [("dmd0d0d0d0d0d0", "Héllo")])
        self.assertEqual(await post(b"x" * 10, length=server_module.MAX_BODY + 1), b"413")
        self.assertEqual(await post(b"", length="ten"), b"400")
        self.assertEqual(len(sent), 1)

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
