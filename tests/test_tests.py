"""The tests themselves: an async test in a plain TestCase never runs (it
returns its coroutine, which unittest counts as a pass)."""

import importlib
import inspect
import pkgutil
import unittest

import tests


def test_classes():
    for module in pkgutil.iter_modules(tests.__path__, "tests."):
        for _, cls in inspect.getmembers(importlib.import_module(module.name), inspect.isclass):
            if issubclass(cls, unittest.TestCase) and cls.__module__ == module.name:
                yield cls


class TestsTest(unittest.TestCase):
    def test_async_tests_are_in_async_test_cases(self):
        stuck = [f"{cls.__name__}.{name}" for cls in test_classes()
                 if not issubclass(cls, unittest.IsolatedAsyncioTestCase)
                 for name, member in vars(cls).items()
                 if name.startswith("test") and inspect.iscoroutinefunction(member)]
        self.assertEqual(stuck, [])

    def test_it_finds_them(self):
        self.assertIn("RadioControlTest", {cls.__name__ for cls in test_classes()})


if __name__ == "__main__":
    unittest.main()
