"""The runner must never report success for tests that failed or did not run."""
import tests  # Must stay first: isolates settings, tools and the network.

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests import run


class Runner(unittest.TestCase):
    CASE = "import unittest\nclass T(unittest.TestCase):\n    def test_one(self): {}\nunittest.main()"

    def execute(self, *arguments, **sources):
        """Run throwaway test files through the real runner."""
        with tempfile.TemporaryDirectory() as folder:
            for name, source in sources.items():
                (Path(folder) / f"test_{name}.py").write_text(source)
            output = io.StringIO()
            with patch.object(run, "TESTS", Path(folder)), contextlib.redirect_stdout(output), \
                    patch.object(run, "command", lambda path, coverage: [sys.executable, str(path)]):
                return run.main(["-j", "4", *arguments]), output.getvalue()

    def test_success_needs_every_file_to_pass(self):
        good = self.CASE.format("pass")
        code, output = self.execute(first=good, second=good)
        self.assertEqual(code, 0)
        self.assertIn("2 tests in 2 files", output)
        self.assertIn("all passed", output)
        code, output = self.execute(first=good, second=self.CASE.format("self.fail('the reason')"))
        self.assertEqual(code, 1)
        self.assertIn("the reason", output)
        self.assertIn("1 file(s) FAILED: test_second.py", output)

    def test_file_that_runs_no_test_or_dies_after_its_tests_fails(self):
        for name, source in {
            "empty": "pass",
            "broken": "import does_not_exist",
            # The isolation guard ends a process this way although all tests passed.
            "guard": self.CASE.format("pass").replace("unittest.main()", "import os; unittest.main(exit=False); os._exit(3)"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.execute(**{name: source})[0], 1)

    def test_hanging_file_is_stopped_and_fails(self):
        code, output = self.execute("--timeout", "1", slow="import time; print('started', flush=True); time.sleep(30)")
        self.assertEqual(code, 1)
        self.assertIn("started", output)
        self.assertIn("Timed out", output)

    def test_every_test_file_is_found(self):
        folder = Path(run.__file__).parent
        self.assertEqual({path.name for path in run.discover([])},
                         {path.name for path in folder.iterdir() if path.name.startswith("test_")})
        self.assertEqual({path.name for path in run.discover(["security", "launcher"])},
                         {"test_security.py", "test_native_launcher.py"})
        self.assertLessEqual(set(run.SLOW), {path.stem for path in run.discover([])})

    def test_unknown_name_is_an_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            run.main(["no-such-test"])
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
