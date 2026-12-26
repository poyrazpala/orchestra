import tests  # Must stay first: isolates settings, tools and the network.

from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from core import providers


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
        return [str(tests.program(self.folder / "tool", "import os, signal, subprocess, sys, time\n" + body))]

    @staticmethod
    def child(late, seconds, first=""):
        """Code that starts a program which writes a file after some time."""
        code = f"import os, time; {first}time.sleep({seconds}); open({str(late)!r}, 'a').close()"
        return f"subprocess.Popen([sys.executable, '-S', '-c', {code!r}])"

    def test_timeout_also_stops_the_programs_a_tool_started(self):
        late = self.folder / "late"
        # A busy computer may need half a second only to start the tool.
        command = self.wrapper(self.child(late, 4) + ".wait()")
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "saniye içinde yanıt vermedi"):
            providers._invoke(command, timeout=1.5)
        self.assertLess(time.monotonic() - started, 3.5)
        time.sleep(3.5)
        self.assertFalse(late.exists(), "a timed-out task kept working")

    def test_timeout_reaches_programs_that_the_tool_starts_at_that_moment(self):
        late = self.folder / "late"
        command = self.wrapper(f"while True:\n    {self.child(late, 2)}\n    time.sleep(0.05)")
        with self.assertRaises(RuntimeError):
            providers._invoke(command, timeout=1)
        late.unlink(missing_ok=True)
        time.sleep(2.5)
        self.assertFalse(late.exists(), "a program started during the stop kept working")

    def test_timeout_reaches_children_that_moved_to_their_own_process_group(self):
        # `opencode run --standalone` starts its server this way.
        late = self.folder / "late"
        command = self.wrapper(self.child(late, 1.5, "" if tests.WINDOWS else "os.setpgid(0, 0); ") + ".wait()")
        with self.assertRaises(RuntimeError):
            providers._invoke(command, timeout=0.7)
        time.sleep(1.5)
        self.assertFalse(late.exists(), "a timed-out task kept working")

    def test_tool_that_ignores_the_first_signal_is_killed(self):
        command = self.wrapper("signal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)")
        started = time.monotonic()
        with self.assertRaises(RuntimeError):
            providers._invoke(command, timeout=0.5)
        self.assertLess(time.monotonic() - started, 5)

    def test_finished_tool_returns_its_output_and_input_reaches_it(self):
        echo = "sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.stderr.write('err'); sys.exit(3)"
        result = providers._invoke(self.wrapper(echo), prompt="şöyle", timeout=5)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "şöyle", "err"))

    def test_arguments_arrive_as_they_are(self):
        words = ['say "hi" & more', "line\nbreak", "%PATH%", "a\\", "", "ş ’"]
        result = providers._invoke([*self.wrapper("sys.stdout.buffer.write(repr(sys.argv[1:]).encode())"), *words], timeout=5)
        self.assertEqual(result.stdout, repr(words))

    def test_only_claude_is_kept_from_sending_statistics_after_its_answer(self):
        with patch.dict(os.environ):
            os.environ.pop("DISABLE_TELEMETRY", None)
            for name, value in (("claude", "1"), ("agy", "None")):
                program = tests.program(self.folder / name, "import os\nprint(os.environ.get('DISABLE_TELEMETRY'))")
                self.assertEqual(providers._invoke([str(program)], timeout=10).stdout.strip(), value)

    def test_missing_program_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "başlatılamadı"):
            providers._invoke([str(self.folder / "missing")])


class WatchedTasks(ProviderCase):
    """With `seen` the output is read while the tool works, and nothing else is different."""

    def tool(self, body):
        return [str(tests.program(self.folder / "codex", "import json, os, subprocess, sys, time\n" + body))]

    def invoke(self, body, seen=lambda event: None, **options):
        return providers._invoke(self.tool(body), session=providers.Session(seen=seen), **{"timeout": 10, **options})

    def test_events_arrive_while_the_tool_is_still_working(self):
        answer = self.folder / "seen"
        body = f"""print(json.dumps({{"n": 1}}), flush=True)
while not os.path.exists({str(answer)!r}):
    time.sleep(0.05)
print(json.dumps({{"n": 2}}))
"""
        events = []
        result = self.invoke(body, lambda event: (events.append(event["n"]), answer.touch()))
        self.assertEqual((result.returncode, events), (0, [1, 2]))

    def test_result_is_the_same_as_without_watching_and_a_failing_watcher_changes_nothing(self):
        body = """sys.stdout.buffer.write(b'{"a": 1}\\r\\nnoise\\n[1]\\n' + sys.stdin.buffer.read())
sys.stderr.write('err'); sys.exit(3)
"""
        def broken(event):
            raise ValueError("watcher")

        command = self.tool(body)
        watched = providers._invoke(command, prompt="şöyle", timeout=10, session=providers.Session(seen=broken))
        plain = providers._invoke(command, prompt="şöyle", timeout=10)
        self.assertEqual((watched.returncode, watched.stdout, watched.stderr), (plain.returncode, plain.stdout, plain.stderr))
        self.assertEqual(watched.stdout, '{"a": 1}\nnoise\n[1]\nşöyle')

    def test_full_pipes_do_not_block_each_other(self):
        body = """sys.stderr.write("e" * 2_000_000)
sys.stderr.flush()
print("o" * 2_000_000, flush=True)
print(len(sys.stdin.read()))
"""
        result = self.invoke(body, prompt="p" * 2_000_000)
        self.assertEqual((result.stdout.split()[-1], len(result.stderr)), ("2000000", 2_000_000))

    def test_tool_that_does_not_read_its_prompt_is_no_error(self):
        self.assertEqual(self.invoke("print('done')", prompt="p" * 2_000_000).stdout, "done\n")

    def test_session_is_known_after_a_timeout(self):
        session = providers.Session(seen=lambda event: None)
        with self.assertRaisesRegex(RuntimeError, "yanıt vermedi"):
            providers._invoke(self.tool("""print('{"thread_id": "id-1"}', flush=True)\ntime.sleep(30)"""),
                              timeout=8, session=session)
        self.assertEqual(session.id, "id-1")

    def test_cancel_stops_a_watched_tool(self):
        self.addCleanup(setattr, providers, "_cancelled", False)
        started = time.monotonic()
        result = self.invoke("print('{}', flush=True)\ntime.sleep(30)", lambda event: providers.cancel(), timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertLess(time.monotonic() - started, 10)

    def test_program_that_keeps_the_pipe_open_does_not_outlast_the_time_limit(self):
        body = "subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(8)'])"
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "yanıt vermedi"):
            self.invoke(body, timeout=1)
        self.assertLess(time.monotonic() - started, 6)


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
        self.assertEqual(list(options["env"]), ["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(list(json.loads(options["env"]["OPENCODE_CONFIG_CONTENT"])), ["permissions"])
        own = {"model": "x/y", "permissions": [{"action": "shell", "resource": "rm *", "effect": "deny"}]}
        with patch.dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps(own)):
            config = json.loads(self.opencode(write=True)[1]["env"]["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual((config["model"], config["permissions"][0]), ("x/y", own["permissions"][0]))
        for broken in ("{", "[]", '{"permissions": "allow"}'):
            with self.subTest(broken=broken), patch.dict(os.environ, OPENCODE_CONFIG_CONTENT=broken), \
                    self.assertRaisesRegex(RuntimeError, "OPENCODE_CONFIG_CONTENT"):
                self.opencode(write=True)

    def test_opencode_may_not_throw_work_away(self):
        """OpenCode has no sandbox. Its `*` matches any text, like the one of fnmatch."""
        _, options = self.opencode(write=True)
        rules = json.loads(options["env"]["OPENCODE_CONFIG_CONTENT"])["permissions"]
        self.assertEqual({(rule["action"], rule["effect"]) for rule in rules}, {("shell", "deny")})
        refused = lambda command: any(fnmatchcase(command, rule["resource"]) for rule in rules)
        for command in ("git reset --hard", "git reset -q --hard HEAD~1", "git -C . reset --hard", "cd x && git clean -fd",
                        "git checkout -- a.py", "git checkout .", "git restore a.py", "git stash drop", "git stash clear",
                        "git branch -D old", "git push --force", "git push --force-with-lease origin main",
                        "git push origin main --force", "git push -f", "git push origin -f", "git push origin +main",
                        "git push origin --delete old", "/usr/bin/git reset --hard"):
            with self.subTest(command=command):
                self.assertTrue(refused(command))
        for command in ("git status --short", "git diff", "git add -A", "git commit -m 'Add a clean start'", "git stash",
                        "git stash pop", "git checkout -b new", "git reset a.py", "git push origin main",
                        "git push origin fix-f --follow-tags", "git branch -d old", "npm run clean -- --force"):
            with self.subTest(command=command):
                self.assertFalse(refused(command))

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
                self.assertIn("analytics.enabled=false", args)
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


class OpenSessions(ProviderCase):
    """A session is continued with the provider's own id, whatever happened to the message before."""

    def fake(self, *results):
        results = list(results)

        def invoke(args, **options):
            self.calls.append((args, options))
            if "--output-last-message" in args:
                Path(args[args.index("--output-last-message") + 1]).write_text("ok")
            stdout, returncode = results.pop(0) if results else ("", 0)
            return subprocess.CompletedProcess(args, returncode, stdout, "")
        return patch.multiple(providers, _invoke=invoke, _executable=lambda provider: f"/fake/{provider}",
                              _project_files=lambda workspace: "src/a.py")

    @staticmethod
    def stream(response, **more):
        return json.dumps({"event": "init"}) + "\n" + json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": response, **more}}), 0

    def test_id_is_kept_after_a_timeout_and_a_failure(self):
        for name, event in (("codex", '{"type":"thread.started","thread_id":"id-1"}'),
                            ("agy", '{"event":"init","session_id":"no","conversation_id":"id-1"}'),
                            ("opencode", '{"type":"text","sessionID":"id-1","part":{}}'),
                            ("claude", '{"type":"system","subtype":"init","session_id":"id-1"}')):
            for end in ("sys.exit(1)", "", "time.sleep(9)")[:3 if "thread_id" in event else 2]:
                with self.subTest(event=event, end=end):
                    tool = tests.program(self.folder / name, f"""import sys, time
print({event!r})
print('text "thread_id": "other"', flush=True)
{end}
""")
                    session = providers.Session()
                    try:
                        providers._invoke([str(tool)], timeout=3, session=session)
                    except RuntimeError as error:
                        self.assertIn("yanıt vermedi", str(error))
                    self.assertEqual(session.id, "id-1")

    def test_every_tool_knows_that_orchestra_started_it(self):
        tool = tests.program(self.folder / "tool", "import os; print(*map(os.environ.get, ('ORCHESTRA_TASK', 'EXTRA', 'HOME')), end='')")
        self.assertEqual(providers._invoke([str(tool)], env={"EXTRA": "x"}).stdout, f"1 x {os.environ['HOME']}")

    def test_codex_resumes_with_the_current_model_effort_and_permission(self):
        task = {"provider": "codex", "model": "m", "effort": "low", "write": True, "role": "computer_use"}
        with self.fake():
            self.assertEqual(providers.run_task(task, self.workspace, "p", providers.Session("id-1")), "ok")
            self.assertEqual(providers.run_task(task, self.workspace, "p", providers.Session()), "ok")
        (args, options), (first, _) = self.calls
        # Codex accepts --sandbox only before `resume`.
        self.assertEqual(args[-3:], ["resume", "id-1", "-"])
        self.assertLess({"--model", "m", "--sandbox", "workspace-write", 'model_reasoning_effort="low"', "--json"}, set(args[:-3]))
        self.assertEqual((options["cwd"], options["prompt"], options["timeout"]), (self.workspace, "p", providers.SESSION_TIMEOUT))
        self.assertNotIn("resume", first)

    def test_codex_failure_shows_the_reason_from_its_events(self):
        events = '{"type":"thread.started","thread_id":"t"}\n{"type":"error","message":"retrying"}\n' \
                 '{"type":"turn.failed","error":{"message":"usage limit reached"}}'
        with self.fake((events, 1)), self.assertRaisesRegex(RuntimeError, r"\(1\): usage limit reached$"):
            providers.run_task({"provider": "codex", "model": "m"}, self.workspace, "p", providers.Session())

    def antigravity(self, *results, session=None, **task):
        with self.fake(*results), patch.object(providers, "_antigravity_models", side_effect=AssertionError("looked up")):
            return providers._run_antigravity({"model": "gemini-x", **task}, self.workspace, "p", session or providers.Session())

    def test_antigravity_reads_the_project_and_nothing_else(self):
        self.antigravity(self.stream("ok"))
        args, options = self.calls[0]
        self.assertEqual((options["cwd"], args[args.index("--mode") + 1]), (self.workspace, "plan"))
        settings = json.loads(args[args.index("--settings") + 1])
        self.assertEqual(settings["permissions"]["deny"], ["command(*)", "write_file(*)"])
        self.assertIs(settings["allowNonWorkspaceAccess"], False)
        self.assertRegex(args[-1], r"(?s)^p\n\n.*Proje dosyaları:\nsrc/a.py$")
        self.assertNotIn("--conversation", args)
        self.antigravity(self.stream("ok"), session=providers.Session("id-1"))
        args, _ = self.calls[1]
        self.assertEqual(args[-4:], ["--conversation", "id-1", "-p", "p"])
        self.assertIn("--settings", args)

    def test_antigravity_writes_only_when_asked_to(self):
        self.antigravity(self.stream("ok"), write=True)
        args, _ = self.calls[0]
        self.assertEqual((args[args.index("--mode") + 1], args[-1]), ("auto", "p"))
        self.assertNotIn("--settings", args)

    def test_antigravity_model_name_is_looked_up_only_when_agy_needs_help_with_it(self):
        catalogue = "gemini-x  Gemini X (High)"
        with self.fake(self.stream("ok"), self.stream("ok")), patch.object(providers, "_antigravity_models", return_value=catalogue):
            for task in ({"model": "Gemini X (High)"}, {"model": "gemini-x", "effort": "high"}):
                providers._run_antigravity(task, self.workspace, "p", providers.Session())
        for args, _ in self.calls:
            self.assertEqual(args[args.index("--model") + 1], "gemini-x")
            self.assertNotIn("--effort", args)

    def test_antigravity_goes_on_after_a_refused_tool(self):
        empty = self.stream("", denied_actions=[{"action": "read_file"}, {"action": "read_file"}])
        self.assertEqual(self.antigravity(empty, self.stream("Answer"), session=providers.Session("id-1")), "Answer")
        args, _ = self.calls[1]
        self.assertEqual(args[-4:-1], ["--conversation", "id-1", "-p"])
        self.assertIn("çağırdın (read_file).", args[-1])
        with self.assertRaisesRegex(RuntimeError, "boş sonuç"):
            self.antigravity(empty, self.stream(None))

    def test_opencode_continues_its_session(self):
        event = json.dumps({"type": "text", "part": {"text": "ok"}}), 0
        with self.fake(event, event):
            for session in (providers.Session(), providers.Session("id-1")):
                providers._run_opencode({"model": "o/m", "write": True}, self.workspace, "p", session)
        (first, _), (second, _) = self.calls
        self.assertNotIn("--session", first)
        self.assertEqual(second[-4:], ["--session", "id-1", "--", "p"])

    @staticmethod
    def claude_stream(result="ok", code=0, **more):
        return json.dumps({"type": "system", "subtype": "init", "session_id": "id-1"}) + "\n" + json.dumps(
            {"type": "result", "is_error": False, "result": result, **more}), code

    def claude(self, *results, session=None, **task):
        with self.fake(*results), patch.object(providers, "_git_folders", return_value=["/repo/.git"]):
            return providers._run_claude({"model": "opus", **task}, self.workspace, "p", session)

    def test_claude_reads_the_project_and_nothing_else(self):
        self.assertEqual(self.claude(self.claude_stream(), session=providers.Session(), effort="high"), "ok")
        args, options = self.calls[0]
        value = lambda name: args[args.index(name) + 1]
        self.assertLess({"-p", "--restricted", "--strict-mcp-config"}, set(args))
        self.assertEqual((value("--model"), value("--effort"), value("--permission-mode"), value("--permission-prompts")),
                         ("opus", "high", "dontAsk", "none"))
        self.assertEqual((value("--tools"), value("--allowedTools")), ("Read,Grep,Glob,WebSearch", "WebSearch"))
        self.assertEqual((options["cwd"], options["prompt"], options["timeout"]), (self.workspace, "p", providers.SESSION_TIMEOUT))
        self.assertNotIn("--resume", args)
        self.assertNotIn("--no-session-persistence", args)
        # Pages can carry text that wants the project's files, so only the role that needs them opens pages.
        self.claude(self.claude_stream(), role="research")
        args, options = self.calls[1]
        self.assertIn("Read,Grep,Glob,WebSearch,WebFetch", args)
        self.assertIn("--no-session-persistence", args)  # Without a session nobody continues it.
        self.assertNotIn("timeout", options)

    @unittest.skipIf(tests.WINDOWS, "Claude Code has no sandbox there")
    def test_claude_writes_only_inside_its_sandbox(self):
        self.claude(self.claude_stream(), session=providers.Session("id-1"), write=True)
        args, options = self.calls[0]
        self.assertEqual(args[args.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Bash", args[args.index("--tools") + 1].split(","))
        self.assertEqual(args[args.index("--allowedTools") + 1], "WebSearch,Bash")
        sandbox = json.loads(args[args.index("--settings") + 1])["sandbox"]
        self.assertEqual((sandbox["enabled"], sandbox["failIfUnavailable"], sandbox["allowUnsandboxedCommands"]), (True, True, False))
        self.assertEqual(sandbox["filesystem"]["denyWrite"], ["/repo/.git", f"{self.workspace}/**/.git"])
        self.assertEqual(options["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"], "1")
        self.assertEqual(args[args.index("--resume") + 1], "id-1")

    def test_claude_gets_the_instructions_of_the_project_once(self):
        (self.workspace / "CLAUDE.md").write_text("önce test", encoding="utf-8")
        for session in (providers.Session(), providers.Session("id-1")):
            self.claude(self.claude_stream(), session=session)
        self.assertEqual(self.calls[0][1]["prompt"], "p\n\nProjenin talimatları (CLAUDE.md):\nönce test")
        self.assertEqual(self.calls[1][1]["prompt"], "p")

    def test_long_or_unreadable_instructions_are_only_named(self):
        for content in (b"x" * (providers.GUIDE_CHARS + 1), b"\xff\xfe"):
            (self.workspace / "AGENTS.md").write_bytes(content)
            self.assertRegex(providers._guides(self.workspace), r"^\n\n.*talimatlarını oku: AGENTS.md$")

    @unittest.skipIf(tests.WINDOWS, "Windows needs a right for links")
    def test_linked_instructions_are_given_once_and_never_from_outside(self):
        (self.workspace / "AGENTS.md").write_text("rules")
        (self.workspace / "CLAUDE.md").symlink_to("AGENTS.md")
        self.assertEqual(providers._guides(self.workspace).count("rules"), 1)
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "x.md").write_text("private")
            (self.workspace / "CLAUDE.md").unlink()
            (self.workspace / "CLAUDE.md").symlink_to(Path(outside) / "x.md")
            text = providers._guides(self.workspace)
            (self.workspace / "CLAUDE.md").unlink()
            (self.workspace / "CLAUDE.md").symlink_to("CLAUDE.md")  # Leads nowhere.
            self.assertIn("rules", providers._guides(self.workspace))
        self.assertNotIn("private", text)
        self.assertIn("talimatlarını oku: CLAUDE.md", text)

    def test_claude_failure_shows_its_reason(self):
        for result, reason in ((self.claude_stream("limit reached", is_error=True), "limit reached"),
                               (self.claude_stream(None, 1, is_error=True, errors=["No conversation"]), "No conversation"),
                               (("not JSON", 0), "JSON olarak okunamadı"), (self.claude_stream(" "), "boş sonuç")):
            with self.subTest(reason=reason), self.assertRaisesRegex(RuntimeError, reason):
                self.claude(result, session=providers.Session("id-1"))

    def test_history_of_a_linked_worktree_is_found(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.workspace, check=True,
                           capture_output=True)
        self.assertEqual(providers._git_folders(self.workspace), [])
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "x")
        linked = self.folder / "linked"
        git("worktree", "add", "-q", str(linked))
        root = os.path.realpath(self.workspace)
        self.assertEqual([os.path.realpath(path) for path in providers._git_folders(linked)],
                         [str(Path(root, ".git")), str(Path(root, ".git", "worktrees", "linked"))])


class TokenCounts(ProviderCase):
    """What one message has used, from what each tool reports about it."""

    def test_codex_sum_of_the_session_is_split_into_messages(self):
        def answered(new, cached, output):
            usage = {"input_tokens": new + cached, "cached_input_tokens": cached, "output_tokens": output}
            return "\n".join(map(json.dumps, ({"type": "thread.started", "thread_id": "t"}, {"type": "turn.completed", "usage": usage})))

        def message(session, events):
            session.tokens = None
            providers._count_codex(session, events, bool(session.id))
            session.id = "t"
            return session.tokens

        session = providers.Session()
        self.assertEqual(message(session, answered(600, 400, 50)), {"input": 600, "cached": 400, "output": 50})
        self.assertEqual(message(session, answered(700, 1300, 80)), {"input": 100, "cached": 900, "output": 30})
        # Nothing was reported for a message that failed. The next one brings the sum that includes it.
        self.assertIsNone(message(session, '{"type": "turn.failed"}\nnoise'))
        self.assertEqual(message(session, answered(900, 1400, 90)), {"input": 200, "cached": 100, "output": 10})
        # A session from before the counting: its first sum belongs to many messages.
        old = providers.Session("t")
        self.assertIsNone(message(old, answered(5000, 0, 10)))
        self.assertEqual(message(old, answered(5100, 0, 15)), {"input": 100, "cached": 0, "output": 5})

    def test_antigravity_adds_both_tries_of_one_message(self):
        used = {"input_tokens": 10, "cache_read_tokens": 90, "output_tokens": 5, "thinking_tokens": 3}
        lines = [json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": text, "usage": used}}) for text in ("", "ok")]
        session = providers.Session("id-1")
        with patch.object(providers, "_invoke", side_effect=[subprocess.CompletedProcess(["agy"], 0, line, "") for line in lines]), \
                patch.object(providers, "_executable", return_value="agy"):
            providers._run_antigravity({"model": "gemini-x"}, self.workspace, "p", session)
        self.assertEqual(session.tokens, {"input": 20, "cached": 180, "output": 10})

    def test_opencode_adds_the_steps_and_ignores_odd_numbers(self):
        steps = [{"tokens": {"input": 7, "output": 2, "reasoning": 1, "cache": {"read": 30, "write": 3}}},
                 {"tokens": {"input": "7", "output": -2, "reasoning": True, "cache": None}}, {"tokens": None}, {}]
        lines = [json.dumps({"type": "step_finish", "part": part}) for part in steps]
        lines.append(json.dumps({"type": "text", "part": {"text": "ok"}}))
        session = providers.Session()
        with patch.object(providers, "_invoke", return_value=subprocess.CompletedProcess(["opencode"], 0, "\n".join(lines), "")), \
                patch.object(providers, "_executable", return_value="opencode"):
            providers._run_opencode({"model": "o/m"}, self.workspace, "p", session)
        self.assertEqual(session.tokens, {"input": 10, "cached": 30, "output": 3})

    def test_claude_counts_text_that_is_new_to_the_cache_as_input(self):
        used = {"input_tokens": 4, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 20}
        line = json.dumps({"type": "result", "result": "ok", "usage": used})
        session = providers.Session("id-1")
        with patch.object(providers, "_invoke", return_value=subprocess.CompletedProcess(["claude"], 0, line, "")), \
                patch.object(providers, "_executable", return_value="claude"):
            providers._run_claude({"model": "opus"}, self.workspace, "p", session)
        self.assertEqual(session.tokens, {"input": 104, "cached": 900, "output": 20})


class ProviderErrors(ProviderCase):
    """The reason a tool gives for a failure is kept apart from what the agent has said."""

    def test_own_text_of_the_tool_holds_no_words_of_the_agent(self):
        said = "usage limit"
        cases = (
            ("codex", "m", [{"type": "item.completed", "item": {"type": "agent_message", "text": said}},
                            {"type": "turn.failed", "error": {"message": "broken"}}], 1),
            ("antigravity", "gemini-x", [{"event": "step_update", "step_update": {"text_delta": said}},
                                         {"event": "result", "result": {"status": "ERROR", "error": "broken"}}], 1),
            ("opencode", "o/m", [{"type": "text", "part": {"text": said}}, {"type": "error", "error": "broken"}], 0),
            ("opencode", "o/m", [{"type": "text", "part": {"text": said}}, {"type": "error", "error": "broken"}], 1),
            ("claude", "opus", [{"type": "result", "is_error": True, "result": "broken"}], 1),
            ("claude", "opus", [{"type": "result", "is_error": False, "result": said, "errors": ["broken"]}], 1),
        )
        for provider, model, events, code in cases:
            with self.subTest(provider=provider, events=events), \
                    self.fake_invoke("\n".join(map(json.dumps, events)), code), \
                    self.assertRaises(providers.ProviderError) as caught:
                providers.run_task({"provider": provider, "model": model}, self.workspace, "p", providers.Session("id-1"))
            self.assertIn("broken", caught.exception.own)
            self.assertNotIn(said, caught.exception.own)


class ProjectFiles(ProviderCase):
    def fill(self, *names):
        for name in names:
            (self.workspace / name).parent.mkdir(parents=True, exist_ok=True)
            (self.workspace / name).write_text("x")

    def test_list_follows_gitignore(self):
        self.fill(".gitignore", "a/ş.py", "build/out.o", "b.py")
        (self.workspace / ".gitignore").write_text("build/\n")
        subprocess.run(["git", "init", "-q", str(self.workspace)], check=True)
        self.assertEqual(sorted(providers._project_files(self.workspace).splitlines()), [".gitignore", "a/ş.py", "b.py"])

    def test_folder_without_git_and_long_lists(self):
        self.fill("b.py", ".secret/key", "a/c.py")
        with patch.dict(os.environ, GIT_CEILING_DIRECTORIES=str(self.folder)):
            self.assertEqual(providers._project_files(self.workspace), "b.py\na/c.py")
            with patch.object(providers, "LISTED_FILES", 1):
                self.assertEqual(providers._project_files(self.workspace), "b.py\n… (liste kısaltıldı)")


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
