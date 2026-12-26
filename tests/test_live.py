import tests  # Must stay first: isolates settings, tools and the network.

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from core import live, usage


ROOT = Path(__file__).resolve().parents[1]
CLAUDE = {"provider": "claude", "model": "sonnet", "effort": "medium"}


class Events(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.gettempdir()).resolve() / "project"

    def path(self, name):
        return str(self.workspace / name)

    def assertActions(self, cases):
        for event, expected in cases:
            with self.subTest(event=event):
                self.assertEqual(live.action(event, self.workspace), expected)

    def test_claude(self):
        def said(*content, **more):
            return {"type": "assistant", "message": {"content": list(content)}, **more}

        def used(name, **arguments):
            return said({"type": "tool_use", "name": name, "input": arguments})

        outside = str(self.workspace.parent / "other.txt")
        self.assertActions([
            (used("Read", file_path=self.path("core/agents.py")), "okuyor: core/agents.py"),
            (used("Read", file_path=outside), f"okuyor: {outside}"),
            (used("Grep", pattern="def ", path="core"), "arıyor: def "),
            (used("Glob", pattern="*.py"), "arıyor: *.py"),
            (used("Bash", command="wc -l meyve.txt", description="d"), "komut: wc -l meyve.txt"),
            (used("WebSearch", query="q"), "webde: q"),
            (used("WebFetch", url="https://example.com"), "webde: https://example.com"),
            (used("Edit", file_path=self.path("a.py")), "yazıyor: a.py"),
            (used("Write", file_path="a.py"), "yazıyor: a.py"),
            (used("NotebookEdit", notebook_path=self.path("n.ipynb")), "yazıyor: n.ipynb"),
            (used("TodoWrite", todos=[]), "TodoWrite"),
            (said({"type": "thinking"}), "düşünüyor"),
            (said({"type": "text", "text": "2"}), "yanıtını yazıyor"),
        ])
        usage_ = {"input_tokens": 2, "cache_creation_input_tokens": 12857, "cache_read_input_tokens": 100, "output_tokens": 17}
        event = {"type": "assistant", "message": {"usage": usage_}, "parent_tool_use_id": None}
        self.assertEqual(live.context(event), 12959)
        self.assertIsNone(live.context({**event, "parent_tool_use_id": "toolu_1"}))

    def test_antigravity(self):
        def step(**update):
            return {"event": "step_update", "step_update": update}

        def used(name, **parameters):
            return step(step_type="tool", tool_name=name, tool_info={"name": name, "parameters": parameters})

        self.assertActions([
            (used("read_file", Path=self.path("meyve.txt")), "okuyor: meyve.txt"),
            (used("run_command", CommandLine="wc -l meyve.txt"), "komut: wc -l meyve.txt"),
            (used("browser_click", Selector="x"), "browser_click"),
            (step(step_type="agent_response", text_delta="2\n"), "yanıtını yazıyor"),
        ])
        used_ = {"input_tokens": 2388, "output_tokens": 2, "thinking_tokens": 0, "cache_read_tokens": 11443}
        self.assertEqual(live.context(step(step_type="agent_response", usage=used_)), 13831)
        self.assertIsNone(live.context(step(step_type="tool", usage=used_)))

    def test_opencode(self):
        def used(name, **arguments):
            return {"type": "tool_use", "part": {"type": "tool", "tool": name, "state": {"input": arguments}}}

        self.assertActions([
            (used("read", path="meyve.txt"), "okuyor: meyve.txt"),
            (used("grep", pattern="^", path="meyve.txt"), "arıyor: ^"),
            (used("shell", command="ls"), "komut: ls"),
            (used("bash", command="ls"), "komut: ls"),
            (used("list", path="."), "list"),
            ({"type": "text", "part": {"text": "2"}}, "yanıtını yazıyor"),
        ])
        tokens = {"input": 219, "output": 3, "reasoning": 28, "cache": {"read": 1280, "write": 5}}
        self.assertEqual(live.context({"type": "step_finish", "part": {"tokens": tokens}}), 1504)

    def test_codex(self):
        def item(kind, **fields):
            return {"type": "item.started", "item": {"type": kind, **fields}}

        self.assertActions([
            (item("command_execution", command="ls"), "komut: ls"),
            (item("command_execution", command="/bin/zsh -lc 'sleep 6; ls'"), "komut: sleep 6; ls"),
            (item("file_change", changes=[{"path": self.path("a.py")}]), "yazıyor: a.py"),
            (item("mcp_tool_call", server="cua_repl", tool="js"), "cua_repl.js"),
            (item("web_search", query="q"), "webde: q"),
            (item("reasoning"), "düşünüyor"),
            (item("agent_message"), "yanıtını yazıyor"),
            (item("todo_list"), None),
        ])
        self.assertIsNone(live.context({"type": "turn.completed", "usage": {"input_tokens": 500}}))

    def test_odd_events_are_skipped(self):
        odd = (None, 1, "x", [], [1], {}, {"a": 1})
        events = [{}, {"type": []}, {"type": "new"}, {"event": "step_update"}]
        for value in odd:
            events += [{"type": "assistant", "message": value}, {"type": "assistant", "message": {"content": value, "usage": value}},
                       {"type": "assistant", "message": {"content": [value, {"type": "tool_use", "name": value, "input": value}]}},
                       {"event": "step_update", "step_update": value},
                       {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": value, "tool_info": value}},
                       {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": value}},
                       {"type": "tool_use", "part": value}, {"type": "tool_use", "part": {"tool": "read", "state": value}},
                       {"type": "step_finish", "part": {"tokens": value}}, {"type": "item.started", "item": value},
                       {"type": "item.started", "item": {"type": value, "changes": value}},
                       {"type": "item.started", "item": {"type": "file_change", "changes": [value]}}]
        for event in events:
            with self.subTest(event=event):
                self.assertIsInstance(live.action(event, self.workspace), (str, type(None)))
                self.assertIsInstance(live.context(event), (int, type(None)))


class Watch(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        patcher = patch.dict(os.environ, ORCHESTRA_HOME=str(self.folder), COLUMNS="200")
        patcher.start()
        self.addCleanup(patcher.stop)

    def status(self, role="execution"):
        return live.status(self.folder, chat="c", role=role, selection=CLAUDE, write=False)

    def files(self):
        return list(live.folder().glob("*"))

    def command(self, text):
        return {"type": "item.started", "item": {"type": "command_execution", "command": text}}

    def test_file_is_there_as_long_as_the_work_goes_on(self):
        with self.status() as current:
            current.seen(self.command("ls"))
            (state,) = live.running()
            self.assertEqual((state["role"], state["action"], state["chat"], state["write"]), ("execution", "komut: ls", "c", False))
            (path,) = self.files()
            if not tests.WINDOWS:
                self.assertEqual((path.stat().st_mode & 0o777, live.folder().stat().st_mode & 0o777), (0o600, 0o700))
        self.assertEqual(self.files(), [])
        for error in (RuntimeError, KeyboardInterrupt):
            with self.assertRaises(error), self.status():
                raise error
            self.assertEqual(self.files(), [])

    def test_new_action_is_written_at_once_and_the_rest_once_a_second(self):
        with self.status() as current:
            current.seen(self.command("one"))
            current.seen({"type": "step_finish", "part": {"tokens": {"input": 7}}})
            self.assertIsNone(live.running()[0]["context"])
            current.written -= 1
            current.seen({})
            self.assertEqual(live.running()[0]["context"], 7)
            current.seen(self.command("two"))
            self.assertEqual(live.running()[0]["action"], "komut: two")

    def test_work_goes_on_when_the_file_cannot_be_written(self):
        with patch.dict(os.environ, ORCHESTRA_HOME=tests.UNWRITABLE), self.status() as current:
            current.seen(self.command("ls"))
            self.assertEqual(live.running(), [])

    def test_file_of_a_dead_program_is_removed_and_a_half_written_one_skipped(self):
        live.folder().mkdir(parents=True)
        (live.folder() / "dead.json").write_text(json.dumps({"role": "testing"}))
        self.assertIn("Çalışan ajan yok.", live.view())
        self.assertEqual(self.files(), [])
        with self.status() as current:
            current.handle.seek(0)
            current.handle.truncate()
            current.handle.write('{"role": ')
            current.handle.flush()
            self.assertEqual((live.running(), len(self.files())), ([], 1))

    def test_program_that_was_killed_leaves_no_agent_behind(self):
        code = ("import sys, time; from core import live\n"
                "with live.status('.', role='testing', selection={'provider': 'codex', 'model': 'm'}):\n"
                "    print(flush=True); time.sleep(30)")
        process = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        process.stdout.readline()
        self.assertEqual(len(live.running()), 1)
        process.kill()
        process.wait()
        self.assertEqual((live.running(), self.files()), ([], []))

    def test_screen(self):
        with self.status() as first, self.status("research") as second:
            first.state["started"] -= 108
            first.seen(self.command("x"))
            second.seen(self.command("python3 -m tests.run"))
            second.state["heard"] -= 200
            second.write()
            lines = live.view().splitlines()
        self.assertEqual(lines[:2], ["Orchestra · 2 ajan çalışıyor", ""])
        self.assertEqual(lines[2], "execution  1 dk 48 sn  claude sonnet, efor medium  komut: x")
        self.assertEqual(lines[3], "research         0 sn  claude sonnet, efor medium  komut: python3 -m tests.run"
                                   "  (3 dk'dır ses yok)")

    def test_text_cannot_move_the_cursor_and_lines_are_cut(self):
        with self.status() as current:
            current.seen(self.command("\x1b[2J\x1b]0;t\x07\r\nfake \u202e\ud83d " + "x" * 100))
            text = live.view()
            with patch.dict(os.environ, COLUMNS="60"):
                cut = live.view()
        self.assertEqual(len(text.splitlines()), 3)
        self.assertTrue(text.splitlines()[2].isprintable())
        self.assertIn("komut:  [2J ]0;t", text)
        self.assertEqual(max(map(len, cut.splitlines())), 60)
        text.encode("utf-8")

    def test_last_finished_messages_of_the_hour(self):
        usage.ledger().parent.mkdir(parents=True, exist_ok=True)
        entry = {"role": "testing", "provider": "claude", "model": "opus", "seconds": 333, "done": True}
        ages = (7200, 900, 800, 720, 30)
        lines = [json.dumps({**entry, "time": time.time() - age, "done": age != 30}) for age in ages]
        usage.ledger().write_text("\n".join([*lines, "{", '{"time": "x"}']) + "\n")
        lines = live.view().splitlines()
        self.assertEqual(lines[:3], ["Çalışan ajan yok.", "", "Son bitenler"])
        self.assertRegex(lines[3], r"^testing    3\d sn önce  claude opus  333 sn  hatalı$")
        self.assertEqual(lines[4:], ["testing    12 dk önce  claude opus  333 sn",
                                     "testing    13 dk önce  claude opus  333 sn"])

    def test_command_prints_once_into_a_pipe(self):
        for args in (["watch"], ["watch", "--once"]):
            result = subprocess.run([sys.executable, ROOT / "orchestra", *args], capture_output=True, encoding="utf-8", timeout=20)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "Çalışan ajan yok.\n", ""))

    def test_screen_is_redrawn_until_ctrl_c(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        screen = Terminal()
        with redirect_stdout(screen), patch.object(live.time, "sleep", side_effect=[None, KeyboardInterrupt]):
            self.assertEqual(live.watch(), 0)
        self.assertEqual(screen.getvalue().count("\x1b[H\x1b[2JÇalışan ajan yok."), 2)


if __name__ == "__main__":
    unittest.main()
