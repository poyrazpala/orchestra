import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import providers


class ProviderCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.workspace = self.folder / "workspace"
        self.workspace.mkdir()
        self.calls = []

    def fake_invoke(self, stdout, returncode=0):
        """Record the command instead of starting it."""
        def invoke(args, **options):
            self.calls.append((args, options))
            return subprocess.CompletedProcess(args, returncode, stdout, "")
        return patch.multiple(providers, _invoke=invoke, _executable=lambda provider: f"/fake/{provider}")


class RunawayTasks(ProviderCase):
    def wrapper(self, body):
        # The codex command is a wrapper too: the real program is its child.
        script = self.folder / "tool"
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
        return [str(script)]

    def test_timeout_also_stops_the_programs_a_tool_started(self):
        late = self.folder / "late"
        command = self.wrapper(f"/bin/sh -c 'sleep 1.5; echo x > \"{late}\"' &\nwait")
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "saniye içinde yanıt vermedi"):
            providers._invoke(command, timeout=0.5)
        self.assertLess(time.monotonic() - started, 1.4)
        time.sleep(1.5)
        self.assertFalse(late.exists(), "a timed-out task kept working")

    def test_timeout_reaches_children_that_moved_to_their_own_process_group(self):
        # `opencode run --standalone` starts its server this way.
        late = self.folder / "late"
        child = f"import os, time; os.setpgid(0, 0); time.sleep(1.5); open({str(late)!r}, 'w').close()"
        command = self.wrapper(f'python3 -c "{child}" &\nwait')
        with self.assertRaises(RuntimeError):
            providers._invoke(command, timeout=0.7)
        time.sleep(1.5)
        self.assertFalse(late.exists(), "a timed-out task kept working")

    def test_tool_that_ignores_the_first_signal_is_killed(self):
        command = self.wrapper("trap '' TERM\nwhile :; do sleep 0.1; done")
        started = time.monotonic()
        with self.assertRaises(RuntimeError):
            providers._invoke(command, timeout=0.5)
        self.assertLess(time.monotonic() - started, 5)

    def test_finished_tool_returns_its_output_and_input_reaches_it(self):
        result = providers._invoke(self.wrapper("cat; echo err >&2; exit 3"), prompt="şöyle", timeout=5)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "şöyle", "err\n"))

    def test_missing_program_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "başlatılamadı"):
            providers._invoke([str(self.folder / "missing")])


class ReadOnlyTasks(ProviderCase):
    """A task without write permission must not depend on the model's good will."""

    TEXT = json.dumps({"type": "text", "part": {"type": "text", "text": "ok"}})

    def opencode(self, **task):
        with self.fake_invoke(self.TEXT):
            self.assertEqual(providers._run_opencode({"model": "opencode/m", **task}, self.workspace, "p"), "ok")
        return self.calls[-1]

    def test_opencode_runs_under_an_agent_that_can_only_read(self):
        args, options = self.opencode(write=False)
        self.assertNotIn("--auto", args)
        # The shared background server ignores the settings of a single run.
        self.assertIn("--standalone", args)
        agent = args[args.index("--agent") + 1]
        config = json.loads(options["env"]["OPENCODE_CONFIG_CONTENT"])
        rules = config["agents"][agent]["permissions"]
        self.assertEqual(rules[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertEqual({rule["action"] for rule in rules[1:]}, {"read", "glob", "grep", "list"})
        self.assertEqual({rule["effect"] for rule in rules[1:]}, {"allow"})
        # A project must not be able to define the agent first or load its own plugins.
        self.assertEqual(options["env"]["OPENCODE_DISABLE_PROJECT_CONFIG"], "1")
        self.assertNotEqual(agent, self.opencode(write=False)[0][args.index("--agent") + 1])

    def test_opencode_keeps_the_users_own_settings_for_write_tasks(self):
        args, options = self.opencode(write=True)
        self.assertIn("--auto", args)
        self.assertIn("--standalone", args)
        self.assertNotIn("--agent", args)
        self.assertIsNone(options.get("env"))

    def test_opencode_replaces_an_inherited_configuration(self):
        with patch.dict(os.environ, OPENCODE_CONFIG_CONTENT='{"permissions": "allow"}'):
            _, options = self.opencode(write=False)
        self.assertIn("agents", json.loads(options["env"]["OPENCODE_CONFIG_CONTENT"]))

    def antigravity(self, answer="ok", **task):
        with self.fake_invoke(json.dumps({"status": "SUCCESS", "response": answer})), \
                patch.object(providers, "_antigravity_models", return_value="gemini-x  Gemini X"):
            return providers._run_antigravity({"model": "gemini-x", **task}, self.workspace, "p")

    def test_antigravity_cannot_run_commands_or_read_the_home_folder(self):
        self.antigravity(write=False)
        args, options = self.calls[-1]
        self.assertEqual(args[args.index("--mode") + 1], "plan")
        denied = json.loads(args[args.index("--settings") + 1])["permissions"]["deny"]
        self.assertEqual(denied, ["command(*)", f"read_file({Path.home()})"])
        self.assertNotEqual(options["cwd"], self.workspace)

    def test_staged_files_are_never_inside_the_home_folder_which_is_denied(self):
        inside = Path.home() / "tmp"
        inside.mkdir(exist_ok=True)
        with patch.object(tempfile, "tempdir", str(inside)):
            self.antigravity(write=False)
        self.assertNotIn(Path.home(), self.calls[-1][1]["cwd"].resolve().parents)

    def test_antigravity_computer_use_keeps_the_commands_the_user_has_allowed(self):
        self.antigravity(answer="UI_OK\nseen", role="computer_use")
        self.assertNotIn("--settings", self.calls[-1][0])

    def test_antigravity_write_task_keeps_the_users_own_permissions(self):
        self.antigravity(write=True)
        args, options = self.calls[-1]
        self.assertNotIn("--settings", args)
        self.assertEqual(options["cwd"], self.workspace)

    def test_empty_antigravity_answer_explains_the_likely_cause(self):
        with self.assertRaisesRegex(RuntimeError, "izin"):
            self.antigravity(answer="  ")

    def test_codex_uses_the_read_only_sandbox_unless_writing_is_allowed(self):
        def invoke(args, **options):
            Path(args[args.index("--output-last-message") + 1]).write_text("ok")
            self.calls.append((args, options))
            return subprocess.CompletedProcess(args, 0, "", "")
        with patch.multiple(providers, _invoke=invoke, _executable=lambda provider: "/fake/codex"):
            for write, sandbox in ((False, "read-only"), (True, "workspace-write")):
                providers._run_codex({"model": "m", "write": write}, self.workspace, "p")
                args, _ = self.calls[-1]
                self.assertEqual(args[args.index("--sandbox") + 1], sandbox)
                self.assertIn('approval_policy="never"', args)
            self.assertEqual(providers._run_codex({"model": "m"}, self.workspace, "p"), "ok")
            args, _ = self.calls[-1]
            self.assertEqual(args[args.index("--sandbox") + 1], "read-only")


class Answers(ProviderCase):
    def test_half_a_character_in_an_answer_can_still_be_saved(self):
        # An agent that cuts a text inside an emoji leaves a lone surrogate, which no file accepts.
        with self.fake_invoke('{"status": "SUCCESS", "response": "ok \\ud83d"}'), \
                patch.object(providers, "_antigravity_models", return_value="gemini-x  Gemini X"):
            answer = providers.run_task({"provider": "antigravity", "model": "gemini-x"}, self.workspace, "p")
        self.assertEqual(answer.encode("utf-8"), b"ok ?")


class StagedFiles(ProviderCase):
    def test_only_files_inside_the_workspace_are_copied(self):
        (self.workspace / "a").mkdir()
        (self.workspace / "a" / "ok.txt").write_text("ok")
        (self.folder / "secret").write_text("secret")
        (self.workspace / "link").symlink_to(self.folder / "secret")
        target = self.folder / "target"
        target.mkdir()
        providers._copy_selected_files(["a/ok.txt"], self.workspace, target)
        self.assertEqual((target / "a" / "ok.txt").read_text(), "ok")
        for name in ("link", "../secret", str(self.folder / "secret"), "a", "missing"):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                providers._copy_selected_files([name], self.workspace, target)
        self.assertEqual([path.name for path in target.iterdir()], ["a"])


if __name__ == "__main__":
    unittest.main()
