"""Planted code, leaked data and permissions wider than a task needs."""
import tests  # Must stay first: isolates settings, tools and the network.

import ast
from fnmatch import fnmatch
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
IGNORED = [".git", *(line.strip("/") for line in (ROOT / ".gitignore").read_text().splitlines() if line[:1] != "#")]


def published(folder=ROOT):
    """Every file that git would publish. Works in a copy without git too."""
    for path in sorted(folder.iterdir()):
        if any(fnmatch(path.name, pattern) for pattern in IGNORED):
            continue
        if path.is_dir() and not path.is_symlink():
            yield from published(path)
        else:
            yield path


FILES = {path.relative_to(ROOT).as_posix(): path for path in published()}
TEXTS = {name: path.read_text(encoding="utf-8") for name, path in FILES.items()}
PRODUCT = {name: text for name, text in TEXTS.items() if not name.startswith("tests/")}
CODE = {name: ast.parse(text) for name, text in PRODUCT.items()
        if name.endswith(".py") or text.startswith("#!/usr/bin/env python3")}
RUST = {name: text for name, text in PRODUCT.items() if name.endswith(".rs") or name == "core/panel.py"}


def mentions(tree):
    """Dotted names used in a file. A function that is only passed on or renamed counts as well."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (f"{alias.name} as {alias.asname}" for alias in node.names if alias.asname)
        elif isinstance(node, ast.ImportFrom):
            yield from (f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, (ast.Name, ast.Attribute)):
            yield ast.unparse(node)


class SourceRules(unittest.TestCase):
    """Constructs that could hide a way in. A new use has to be added here on purpose."""

    def test_every_program_is_checked(self):
        self.assertLessEqual({"orchestra", "core/panel.py", "core/providers.py", "core/agents.py", "core/usage.py", "core/doctor.py",
                              "hooks/agy_hook.py", "benchmark/orchestra-benchmark", "benchmark/orchestra_benchmark.py"}, set(CODE))
        self.assertIn("native/orchestra_panel.rs", RUST)

    def test_programs_are_started_and_stopped_only_in_known_places(self):
        risky = re.compile(
            r"(builtins\.)?(eval|exec|compile|__import__|getattr|globals|vars|breakpoint)"
            r"|os\.(system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*|kill\w*)"
            r"|subprocess\.(run|Popen|call|check_\w+|get\w+)|importlib.*|runpy.*"
            r"|(builtins|os|subprocess|sys|shutil|signal) as \w+")
        self.assertEqual({(name, used) for name, tree in CODE.items() for used in mentions(tree) if risky.fullmatch(used)}, {
            ("core/panel.py", "subprocess.Popen"),
            ("core/panel.py", "subprocess.check_output"), ("core/panel.py", "subprocess.run"),
            ("core/system.py", "subprocess.Popen"), ("core/system.py", "subprocess.run"), ("core/system.py", "os.kill"),
            ("core/system.py", "os.execv"),
            (".github/panel.py", "subprocess.Popen"), (".github/panel.py", "subprocess.run"),
            ("benchmark/orchestra_benchmark_providers.py", "os.killpg"),
            # Reads a field whose name is written next to it.
            ("benchmark/orchestra_benchmark.py", "getattr"), ("benchmark/orchestra_benchmark_matrix_report.py", "getattr"),
            ("benchmark/orchestra_benchmark_providers.py", "getattr"),
            # Starts the sandbox for the answers to the hard tasks.
            ("benchmark/hard/sandbox.py", "subprocess.Popen"),
            # Run only in this sandbox. They call a method whose name is written in the check.
            ("benchmark/hard/tasks/queue/checks.py", "getattr"), ("benchmark/hard/tasks/buffer/checks.py", "getattr"),
            ("benchmark/hard/tasks/rangemap/good_tests.py", "getattr"),
        })

    def test_only_harmless_standard_modules_are_imported(self):
        network = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
                   "socketserver", "asyncio", "webbrowser"}
        hidden_code = {"pickle", "marshal", "shelve", "ctypes", "code", "codeop", "pty", "base64", "binascii", "codecs",
                       "zlib", "gzip", "bz2", "lzma", "zipimport"}
        allowed = (sys.stdlib_module_names - network - hidden_code) | {"core", "hooks", "benchmark"}
        # The programs of the hard tasks import each other. They run only in the sandbox.
        programs = {"buffer", "shop", "jobqueue", "calc", "limiter", "share", "rangemap"}
        programs |= {f"ref_{name}" for name in programs} | {"sandbox_tools"}
        found = set()
        for name, tree in CODE.items():
            known = allowed | programs if name.startswith("benchmark/hard/tasks/") else allowed
            for node in ast.walk(tree):
                modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                           else [node.module] if isinstance(node, ast.ImportFrom) and not node.level else [])
                found |= {(name, module) for module in modules if module.split(".")[0] not in known}
        # The job objects and the short file names of Windows.
        self.assertEqual(found, {("core/system.py", "ctypes"), ("hooks/agy_hook.py", "ctypes")})

    def test_every_text_file_is_read_and_written_as_utf8(self):
        """Windows would use the code page of the country."""
        for name, tree in CODE.items():
            for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
                used = ast.unparse(call.func)
                mode = next((ast.unparse(arg) for arg in call.args[:2] if isinstance(arg, ast.Constant)), "")
                if used.startswith(("os.", "tarfile.")) or used.rpartition(".")[2] not in ("open", "read_text", "write_text", "fdopen",
                                                                                          "NamedTemporaryFile"):
                    continue
                with self.subTest(file=name, line=call.lineno):
                    self.assertTrue("b" in mode or "encoding" in {keyword.arg for keyword in call.keywords}, ast.unparse(call))

    def test_no_command_passes_through_a_shell(self):
        for name, tree in CODE.items():
            for node in ast.walk(tree):
                if isinstance(node, ast.keyword):
                    self.assertNotEqual(node.arg, "shell", f"{name}:{node.value.lineno}")

    def test_panel_starts_only_the_model_catalog_and_opens_no_connection(self):
        commands = [match for text in RUST.values() for match in re.findall(r"Command::new\(.*", text)]
        self.assertEqual(commands, ["Command::new(root.join(PROGRAM))"])
        for name, text in RUST.items():
            with self.subTest(file=name):
                self.assertNotRegex(text, r"\bunsafe\b|\breqwest\b|\bhyper\b|TcpStream|UdpSocket|include_bytes!|libc::")

    def test_outside_addresses_are_the_known_sources(self):
        hosts = {(name, host) for name, text in PRODUCT.items() if name in CODE or name in RUST or name.endswith(".sh")
                 for host in re.findall(r"\b(?:https?|wss?|ssh|git)://([^/\s\"')]+)", text)}
        self.assertEqual(hosts, {("core/panel.py", "github.com"), ("core/panel.py", "rustup.rs")})

    def test_no_provider_is_told_to_skip_its_permissions(self):
        for name, text in PRODUCT.items():
            with self.subTest(file=name):
                self.assertNotRegex(text, r"(?<!Do not use `)(--dangerously|--yolo)|danger-full-access|bypass-approvals|--no-sandbox")


class PublishedFiles(unittest.TestCase):
    def test_no_secret_or_personal_data(self):
        private = re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY|\bsk-[A-Za-z0-9_-]{20,}|\bgh[pousr]_\w{30,}|\bgithub_pat_\w{20,}"
            r"|\bAIza[\w-]{30,}|\bAKIA[0-9A-Z]{16}|\bxox[abp]-[\w-]{10,}|\beyJ[\w-]{20,}\.[\w-]{10,}"
            r"|/Users/(?!Shared\b)\w+|\b[\w.+-]+@(?!example\.)[\w-]+\.(com|net|org|edu|tr|io)\b")
        found = {name: match[0] for name, text in TEXTS.items() if (match := private.search(text))}
        self.assertEqual(found, {})

    def test_no_hidden_text(self):
        # Invisible and right-to-left characters can make code read differently from what it does.
        invisible = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
        for name, text in TEXTS.items():
            with self.subTest(file=name):
                self.assertIsNone(invisible.search(text))
                self.assertNotRegex(text, r"[A-Za-z0-9+/]{160,}|(\\x[0-9a-fA-F]{2}){12,}", "encoded data")

    def test_nothing_points_outside_and_only_programs_can_be_started(self):
        self.assertEqual([name for name, path in FILES.items() if path.is_symlink()], [])
        self.assertEqual({name for name, path in FILES.items() if os.access(path, os.X_OK)}, {
            "orchestra", "benchmark/orchestra-benchmark", "benchmark/orchestra-hard", "benchmark/orchestra-matrix", "benchmark/orchestra-v3",
            ".agents/skills/antigravity-delegation/scripts/delegate.py",
        } if not tests.WINDOWS else set(FILES))  # Windows does not know such a mark.


class Isolation(unittest.TestCase):
    """The guard in tests/__init__.py is itself checked in a child process, where it may fail."""

    PROBE = "orchestra-isolation-probe"  # Never exists, so nothing is lost if the guard should fail.

    def attempt(self, *codes):
        """Start all attempts at once; each swallows its own error, as product code may do."""
        processes = [subprocess.Popen(
            [sys.executable, "-c", f"import tests\ntry:\n    {code}\nexcept Exception: pass"], cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE) for code in codes]
        return [(code, process.communicate(timeout=60)[1], process.returncode) for code, process in zip(codes, processes)]

    def test_live_data_tools_and_the_network_are_blocked_even_when_the_error_is_swallowed(self):
        live = [f"open(tests.LIVE_DIRS[{index}] / '{self.PROBE}')" for index in range(len(tests.LIVE_DIRS))]
        for code, stderr, returncode in self.attempt(
            *live,
            f"import pathlib; (tests.LIVE_DIRS[2] / '{self.PROBE}').mkdir()",
            f"import os; os.remove(str(tests.LIVE_DIRS[1] / '{self.PROBE}'))",
            f"import os; os.rename(tests.HOME / 'a', tests.LIVE_DIRS[3] / '{self.PROBE}')",
            f"link = tests.HOME / 'l'; link.symlink_to(tests.LIVE_DIRS[2]); open(link / '{self.PROBE}')",
            "import subprocess; subprocess.run(['codex', '--version'])",
            "import subprocess; subprocess.run('agy --version', shell=True)",
            "import subprocess; subprocess.run(['/usr/local/bin/opencode', '--version'])",
            "import subprocess; subprocess.run(['git', 'ls-remote', 'https://example.com/x.git'])",
            "import urllib.request; urllib.request.urlopen('https://example.com')",
            "import socket; socket.create_connection(('93.184.216.34', 80), timeout=1)",
            "import os; os.kill(1, 15)",
        ):
            with self.subTest(code=code):
                self.assertEqual(returncode, 3, stderr[-500:])
                self.assertIn("ISOLATION FAILED", stderr)

    def test_harmless_work_is_allowed_and_leaves_nothing_behind(self):
        code = ("import pathlib, socket, subprocess, sys; assert pathlib.Path.home() == tests.HOME != tests.REAL_HOME; "
                "server = socket.create_server(('127.0.0.1', 0)); socket.create_connection(server.getsockname()).close(); "
                "child = subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE); child.kill(); child.wait(); "
                "print(tests.SANDBOX, file=sys.stderr)")
        (_, stderr, returncode), = self.attempt(code)
        self.assertEqual(returncode, 0, stderr)
        self.assertNotEqual(stderr, "", "the attempt itself failed")
        self.assertFalse(Path(stderr.strip()).exists())

    def test_importing_the_program_before_the_guard_is_an_error(self):
        result = subprocess.run([sys.executable, "-c", "from core import providers; import tests"], cwd=ROOT, capture_output=True, text=True)
        self.assertIn("must come before", result.stderr)

    def test_every_test_file_is_isolated_first(self):
        for path in (ROOT / "tests").glob("test_*.py"):
            body = [node for node in ast.parse(path.read_text(encoding="utf-8")).body
                    if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
                    and not (isinstance(node, ast.ImportFrom) and node.module == "__future__")]
            with self.subTest(file=path.name):
                self.assertEqual(ast.unparse(body[0]), "import tests")


if __name__ == "__main__":
    unittest.main()
