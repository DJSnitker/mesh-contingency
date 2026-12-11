import contextlib
import io
import stat
import tempfile
import unittest
from pathlib import Path

from mesh_contingency.people import People
from mesh_contingency.state import Store

DANA = "dmd0d0d0d0d0d0"


class PeopleTest(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "people.json"
        self.people = People(Store(self.path))

    def test_set_kept_and_cleared(self):
        self.assertIsNone(self.people.set(DANA.upper(), "  Dana ", "Reyes  Ortiz", "  Shelter lead  \n555-0100 \n"))
        self.assertEqual(self.people.snapshot(), {"d0d0d0d0d0d0": {"first": "Dana", "last": "Reyes Ortiz",
                                                                   "note": "Shelter lead\n555-0100"}})
        self.assertEqual(People(Store(self.path)).snapshot(), self.people.snapshot())  # across a restart
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertNotIn("Dana", self.out.getvalue())  # the log never has who
        self.assertNotIn("Shelter", self.out.getvalue())
        self.assertIsNone(self.people.set(DANA))
        self.assertEqual(self.people.snapshot(), {})

    def test_mistakes(self):
        self.assertEqual(self.people.set("dm123", "Dana"), "Pick a contact.")
        self.assertEqual(self.people.set("chd0d0d0d0d0d0", "Dana"), "Pick a contact.")
        self.assertEqual(self.people.set(DANA, "x" * 41), "A first or last name is at most 40 characters.")
        self.assertEqual(self.people.set(DANA, "Dana", note="x" * 501), "A note is at most 500 characters.")
        self.assertIsNone(self.people.set(DANA, note="x" * 500))
        self.people.set(DANA)
        self.assertEqual(self.people.snapshot(), {})

    def test_from_before_notes(self):
        self.path.write_text('{"people": {"d0d0d0d0d0d0": {"first": "Dana", "last": "", "team": "team-comm"}}}')
        self.assertEqual(People(Store(self.path)).snapshot(), {"d0d0d0d0d0d0": {"first": "Dana", "last": "",
                                                                                "note": ""}})

    def test_a_damaged_file(self):
        self.path.write_text('{"people": []}')
        self.assertEqual(People(Store(self.path)).snapshot(), {})
