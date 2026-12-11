import contextlib
import io
import unittest
from unittest import mock

from mesh_contingency import service


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.out))
        self.call = self.enterContext(mock.patch("mesh_contingency.service.subprocess.call", return_value=0))

    def test_up_starts_the_service(self):
        service.up([])
        self.call.assert_called_once_with(["systemctl", "--user", "start", "mesh-contingency"])
        self.assertIn("Started.", self.out.getvalue())

    def test_down_stops_the_service(self):
        service.down([])
        self.call.assert_called_once_with(["systemctl", "--user", "stop", "mesh-contingency"])
        self.assertIn("Stopped;", self.out.getvalue())

    def test_a_failure_is_passed_on(self):
        self.call.return_value = 5  # no such unit
        for command in (service.up, service.down):
            with self.assertRaises(SystemExit) as stopped:
                command([])
            self.assertEqual(stopped.exception.code, 5)
        self.assertEqual(self.out.getvalue(), "")  # systemctl said why

    def test_log_becomes_journalctl(self):
        with mock.patch("mesh_contingency.service.os.execvp") as execvp:
            service.log([])
        execvp.assert_called_once_with(
            "journalctl", ["journalctl", "--user", "-u", "mesh-contingency", "-f", "-o", "cat"])

    def test_without_systemd(self):
        self.call.side_effect = FileNotFoundError
        with self.assertRaisesRegex(SystemExit, "no systemctl here"):
            service.up([])
        with mock.patch("mesh_contingency.service.os.execvp", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(SystemExit, "no journalctl here"):
                service.log([])

    def test_help_and_mistakes_do_nothing(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for command, args, code in ((service.down, ["--help"], 0), (service.down, ["now"], 2)):
                with self.assertRaises(SystemExit) as stopped:
                    command(args)
                self.assertEqual(stopped.exception.code, code)
        self.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
