import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
DELEGATE = REPO / ".agents/skills/antigravity-delegation/scripts/delegate.py"
FAKE = '''import json, os, pathlib, sys

args = sys.argv[1:]
cwd = pathlib.Path.cwd()
files = {
    path.relative_to(cwd).as_posix(): path.read_text()
    for path in sorted(cwd.rglob("*")) if path.is_file() and path.suffix.lower() != ".exe"
}
pathlib.Path(os.environ["TEST_AGY_LOG"]).write_text(
    json.dumps({"args": args, "cwd": str(cwd), "files": files})
)

if args == ["models"]:
    print(os.environ.get("TEST_AGY_MODELS", "Gemini (gemini-test)\\nClaude (claude-test)"))
    sys.exit(0)

mode = os.environ.get("TEST_AGY_MODE", "success")
if mode == "cli-error":
    print("agy: not signed in", file=sys.stderr)
    print(json.dumps({"status": "ERROR", "error": "sign-in required"}))
    sys.exit(3)
if mode == "not-success":
    print(json.dumps({"status": "ERROR", "error": "quota exceeded"}))
    sys.exit(0)
if mode == "malformed":
    print("not json")
    sys.exit(0)
if mode == "blank-response":
    print(json.dumps({"status": "SUCCESS", "response": "   "}))
    sys.exit(0)
print(json.dumps({
    "status": "SUCCESS",
    "response": os.environ.get("TEST_AGY_RESPONSE", "review complete"),
    "usage": {"input_tokens": 12},
}))
'''


class AntigravityDelegation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.log = self.workspace / ".agy-log"
        self.tmp = self.workspace / ".tmp"
        self.tmp.mkdir()
        self.env = dict(
            os.environ,
            PATH=f"{self.workspace}{os.pathsep}{os.environ['PATH']}",
            TEST_AGY_LOG=str(self.log),
            TMPDIR=str(self.tmp),  # Windows reads TEMP.
            TEMP=str(self.tmp),
            PYTHONDONTWRITEBYTECODE="1",
        )
        tests.program(self.workspace / "agy", FAKE)
        rules = {"permissions": {"deny": ["command(*)", f"read_file({os.environ['HOME']})"]}}
        self.read_only = "--settings=" + json.dumps(rules)

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, str(DELEGATE), *args], cwd=self.workspace, env=self.env,
            text=True, capture_output=True, timeout=30,
        )

    def logged(self):
        return json.loads(self.log.read_text())

    def test_models_delegates_cleanly_to_agy_models(self):
        result = self.invoke("models")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Gemini (gemini-test)\nClaude (claude-test)\n")
        log = self.logged()
        self.assertEqual(log["args"], ["models"])
        self.assertEqual(log["files"], {})
        self.assertNotEqual(Path(log["cwd"]).resolve(), self.workspace.resolve())
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_run_stages_only_explicit_files_and_forwards_all_options(self):
        (self.workspace / "review.patch").write_text("diff --git a/x b/x\n")
        (self.workspace / "src").mkdir()
        (self.workspace / "src" / "app.py").write_text("print('ok')\n")
        (self.workspace / "private.txt").write_text("secret\n")
        result = self.invoke(
            "run", "--model", "gemini-test", "--conversation", "conv-123",
            "--timeout", "45s", "--file", "review.patch", "--file", "src/app.py",
            "--", "Review only these files.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["status"], "SUCCESS")
        self.assertEqual(payload["response"], "review complete")
        self.assertEqual(payload["usage"], {"input_tokens": 12})
        log = self.logged()
        self.assertEqual(log["args"], [
            "--mode", "plan", "--sandbox", self.read_only, "--output-format", "json",
            "--print-timeout=45s", "--print=Review only these files.",
            "--model=gemini-test", "--conversation=conv-123",
        ])
        self.assertEqual(log["files"], {
            "review.patch": "diff --git a/x b/x\n",
            "src/app.py": "print('ok')\n",
        })
        self.assertNotIn("private.txt", log["files"])
        self.assertNotEqual(Path(log["cwd"]).resolve(), self.workspace.resolve())
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_run_defaults_and_prompt_option(self):
        (self.workspace / "note.txt").write_text("note")
        result = self.invoke("run", "--file", "note.txt", "--prompt", "Summarize note.txt")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.logged()
        self.assertEqual(log["args"], [
            "--mode", "plan", "--sandbox", self.read_only, "--output-format", "json",
            "--print-timeout=2m", "--print=Summarize note.txt",
        ])
        self.assertEqual(log["files"], {"note.txt": "note"})

        result = self.invoke("run", "--model", "gemini-test", "--effort", "medium", "--write", "--",
                             "Edit authorized workspace files")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.logged()
        self.assertEqual(log["args"], [
            "--mode", "auto", "--sandbox", "--output-format", "json",
            "--print-timeout=2m", "--print=Edit authorized workspace files",
            "--model=gemini-test", "--effort=medium",
        ])
        self.assertEqual(Path(log["cwd"]).resolve(), self.workspace.resolve())

    def test_staged_files_are_never_inside_the_home_folder_which_is_denied(self):
        home = self.workspace / ("home x" if tests.WINDOWS else 'home "x"')
        (home / "tmp").mkdir(parents=True)
        self.env.update(**tests.home(home), TMPDIR=str(home / "tmp"), TEMP=str(home / "tmp"))
        (self.workspace / "note.txt").write_text("note")
        result = self.invoke("run", "--file", "note.txt", "--", "Summarize")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.logged()
        self.assertEqual(log["files"], {"note.txt": "note"})
        self.assertNotIn(home.resolve(), Path(log["cwd"]).resolve().parents)
        settings, = (value for value in log["args"] if value.startswith("--settings="))
        denied = json.loads(settings.partition("=")[2])["permissions"]["deny"]
        self.assertIn(f"read_file({home})", denied)
        self.assertFalse(Path(log["cwd"]).exists())

    def test_rejects_unsafe_paths_without_invoking_agy(self):
        outside_dir = tempfile.TemporaryDirectory()
        self.addCleanup(outside_dir.cleanup)
        outside = Path(outside_dir.name) / "outside.txt"
        outside.write_text("outside")
        (self.workspace / "inside.txt").write_text("inside")
        (self.workspace / "link-out.txt").symlink_to(outside)
        cases = (
            "../outside.txt", str(outside), "sub/../../outside.txt", "link-out.txt", "missing.txt", ".tmp",
        )
        for relative in cases:
            with self.subTest(relative=relative):
                if self.log.exists():
                    self.log.unlink()
                result = self.invoke("run", "--file", relative, "--", "Review")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(f"kopyalanamadı: {relative}", result.stderr)
                self.assertFalse(self.log.exists(), "agy must not run for rejected paths")
                self.assertEqual(list(self.tmp.iterdir()), [])

    def test_rejects_unclear_orders_without_invoking_agy(self):
        for args in ((), ("run",), ("run", "--", " "), ("run", "--write", "--file", "a", "--", "Edit"),
                     ("run", "--effort", "huge", "--", "Review"), ("run", "--", "two", "prompts"), ("run", "--mod", "m", "--", "p")):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args).returncode, 2)
                self.assertFalse(self.log.exists())

    def test_fails_cleanly_on_non_success_json(self):
        self.env["TEST_AGY_MODE"] = "not-success"
        result = self.invoke("run", "--", "Review")
        self.assertEqual(result.returncode, 1)
        self.assertIn("quota exceeded", result.stderr)

    def test_fails_cleanly_on_malformed_json(self):
        self.env["TEST_AGY_MODE"] = "malformed"
        result = self.invoke("run", "--", "Review")
        self.assertEqual(result.returncode, 1)
        self.assertIn("did not return one successful JSON response", result.stderr)
        self.assertIn("not json", result.stderr)

    def test_rejects_success_with_blank_response(self):
        self.env["TEST_AGY_MODE"] = "blank-response"
        result = self.invoke("run", "--", "Review")
        self.assertEqual(result.returncode, 1)
        self.assertIn("did not return one successful JSON response", result.stderr)
        self.assertIn("permission", result.stderr)

    def test_propagates_cli_failure_with_stderr_and_json_error(self):
        self.env["TEST_AGY_MODE"] = "cli-error"
        result = self.invoke("run", "--", "Review")
        self.assertEqual(result.returncode, 3)
        self.assertIn("agy: not signed in", result.stderr)
        self.assertIn("sign-in required", result.stderr)


if __name__ == "__main__":
    unittest.main()
