"""What differs between the systems: locks, commands of npm, programs that are in use, and code pages."""
import tests  # Must stay first: isolates settings, tools and the network.

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import system


ROOT = Path(__file__).resolve().parents[1]
# The last line of the files that npm and pnpm write for a tool.
NPM = '@ECHO off\r\nSET "_prog=node"\r\nendLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\{}" %*\r\n'
PNPM = '@IF EXIST "%~dp0\\node.exe" (\r\n  "%~dp0\\node.exe"  "%~dp0\\{0}" %*\r\n) ELSE (\r\n  node  "%~dp0\\{0}" %*\r\n)\r\n'
NPM_EXE = '@ECHO off\r\n"%dp0%\\{}"   %*\r\n'


class SystemCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()

    def python(self, code, **options):
        return subprocess.Popen([sys.executable, "-c", f"import sys\nfrom core import system\n{code}"], cwd=ROOT,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)


class Locks(SystemCase):
    def test_second_program_waits_or_is_told(self):
        path = self.folder / "file"
        code = f"file = open({str(path)!r}, 'a+', encoding='utf-8'); system.lock(file{{}}); print(file.seek(0), file.read())"
        with path.open("a+", encoding="utf-8") as handle:
            handle.write("content")
            handle.flush()
            system.lock(handle)
            refused, waiting = self.python(code.format(", wait=False")), self.python(code.format(""))
            self.assertIn(b"BlockingIOError", refused.communicate(timeout=20)[1])
            self.assertIsNone(waiting.poll())
            # The owner goes on where it was, and others can still read.
            handle.write(" and more")
            handle.flush()
            self.assertEqual(path.read_text(encoding="utf-8"), "content and more")
        stdout, stderr = waiting.communicate(timeout=20)
        self.assertEqual(stdout.split(maxsplit=1)[1].strip(), b"content and more", stderr)


class Commands(SystemCase):
    def shim(self, text, target, content="#!/usr/bin/env node\n"):
        path = self.folder / target.replace("\\", os.sep)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        shim = self.folder / "codex.cmd"
        shim.write_text(text.format(target.replace("\\", os.sep)))
        return shim, str(path)

    def test_program_behind_a_command_file_of_npm_is_started_directly(self):
        with patch("shutil.which", return_value="/tools/node.exe"):
            for text in (NPM, PNPM):
                with self.subTest(text=text):
                    shim, target = self.shim(text, "node_modules\\@openai\\codex\\bin\\codex.js")
                    self.assertEqual(system.real_command(shim), ["/tools/node.exe", target])
            shim, target = self.shim(NPM_EXE, "node_modules\\claude\\bin\\claude.exe")
            self.assertEqual(system.real_command(shim), [target])
            own = self.folder / "node.exe"
            own.touch()
            shim, target = self.shim(NPM, "x.js")
            self.assertEqual(system.real_command(shim), [str(own), target])
        self.assertEqual(system.real_command("/bin/codex"), [str(Path("/bin/codex"))])

    def test_command_file_with_an_unknown_content_is_not_given_to_cmd(self):
        shim = self.folder / "codex.cmd"
        for text in ("@echo off\r\npowershell %*\r\n", NPM.format("missing.js"), ""):
            with self.subTest(text=text), self.assertRaisesRegex(OSError, "komut dosyası"):
                shim.write_text(text)
                system.real_command(shim)

    def test_result_of_the_other_program_is_passed_on(self):
        process = self.python("sys.exit(system.become(sys.executable, ['-c', 'import sys; print(sys.argv[1:]); sys.exit(5)', 'a b']))")
        stdout, stderr = process.communicate(timeout=20)
        self.assertEqual((process.returncode, stdout.strip()), (5, b"['a b']"), stderr)

    @unittest.skipUnless(tests.WINDOWS, "Only Windows has such a low limit")
    def test_too_long_message_is_explained(self):
        with self.assertRaisesRegex(OSError, "32 bin"):
            system.Program([sys.executable, "-c", "x" * 40_000])


class Files(SystemCase):
    def test_running_program_is_replaced(self):
        tool = tests.program(self.folder / "tool", "import time; print('old', flush=True); time.sleep(20)")
        new = tests.program(self.folder / "new", "print('new')")
        running = subprocess.Popen([tool], stdout=subprocess.PIPE)
        self.addCleanup(running.communicate)
        self.addCleanup(running.kill)
        self.assertEqual(running.stdout.readline().strip(), b"old")
        system.replace_program(new, tool)
        self.assertEqual(subprocess.check_output([tool]).strip(), b"new")
        self.assertIsNone(running.poll())
        self.assertFalse(new.exists())

    def test_files_that_git_marks_read_only_are_deleted_too(self):
        source = self.folder / "source"
        pack = source / ".git/objects/pack/a.idx"
        pack.parent.mkdir(parents=True)
        pack.touch()
        pack.chmod(0o400)
        system.delete_folder(source)
        self.assertFalse(source.exists())


class CodePage(SystemCase):
    """The programs write UTF-8 even where the system would choose something else, as Windows does in a pipe."""

    def test_turkish_text_survives(self):
        environment = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        name = "çalışma ığüş ✓"
        folder = self.folder / name
        folder.mkdir()
        plan = folder / "plan.json"
        plan.write_text(json.dumps({"tasks": [{"id": "a", "provider": "codex", "model": "m", "prompt": "ş ✓"}]},
                                   ensure_ascii=False), encoding="utf-8")
        result = subprocess.run([sys.executable, ROOT / "orchestra", "run", plan, "--dry-run"], env=environment, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"Çalışma dizini  {folder}", result.stdout.decode("utf-8"))

    def test_hook_reads_and_writes_what_the_chat_uses(self):
        environment = {**os.environ, **tests.home(self.folder), "PYTHONIOENCODING": "cp1252", "CLAUDE_CODE_ENTRYPOINT": "cli"}
        environment.pop("ORCHESTRA_HOME")
        for role, provider in (("chief", "codex"), ("testing", "codex")):
            subprocess.run([sys.executable, ROOT / "orchestra", "roles", "set", role, provider, "m", "--host", "claude"],
                           env=environment, check=True, capture_output=True)
        event = {"session_id": "c", "transcript_path": "", "hook_event_name": "UserPromptSubmit", "prompt": "şöyle ✓"}
        result = subprocess.run([sys.executable, "-I", "-S", ROOT / "hooks/claude_hook.py"], env=environment, capture_output=True,
                                input=json.dumps(event, ensure_ascii=False).encode())
        self.assertIn("Chief'i ayrı bir oturumda", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
        waiting = self.folder / ".orchestra/chats/claude/c/messages.jsonl"
        self.assertEqual(json.loads(waiting.read_text(encoding="utf-8")), "şöyle ✓")


if __name__ == "__main__":
    unittest.main()
