import tests  # Must stay first: isolates settings, tools and the network.

import os
from io import BytesIO
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from core import panel


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "orchestra"
LAUNCHER = ROOT / "core/panel.py"
TAG = runpy.run_path(str(LAUNCHER))["TAG"]
VERSION = TAG.removeprefix("rust-v")
main = runpy.run_path(str(PROGRAM))["main"]
LOCKFILE = f'[[package]]\nname = "codex-cli"\nversion = "{VERSION}"\n'


def tool_output(command, **_):
    """Git reports the release commit; a Codex binary reports the release version."""
    return f"codex-cli {VERSION}\n" if command[1:] == ["--version"] else "release-commit\n"


def fetch_program(name, tag, folder):
    program = folder / name
    program.write_text(tag)
    return program


class NativeLauncherTests(unittest.TestCase):
    def test_new_official_binary_expires_the_background_check(self):
        is_recent = runpy.run_path(str(LAUNCHER))["update_is_recent"]
        with tempfile.TemporaryDirectory() as directory:
            checked_at = Path(directory) / "update.checked"
            official = Path(directory) / "codex"
            checked_at.touch()
            official.touch()
            prior_check = checked_at.stat().st_mtime - 60
            os.utime(checked_at, (prior_check, prior_check))
            with patch("shutil.which", return_value=str(official)):
                self.assertFalse(is_recent(checked_at))
            with patch("shutil.which", return_value=str(PROGRAM)):
                self.assertTrue(is_recent(checked_at))
            with patch("shutil.which", return_value=None):
                self.assertTrue(is_recent(checked_at))

    def test_update_builds_only_a_newer_stable_release(self):
        for published, expected in (("0.179.0", True), ("0.173.0", False), ("0.172.0", False)):
            with self.subTest(published=published), tempfile.TemporaryDirectory() as directory:
                update = runpy.run_path(str(LAUNCHER))["update"]
                build_dir = Path(directory)
                binary = build_dir / "codex"
                binary.touch()
                calls = []
                with (
                    patch.dict(update.__globals__, BUILD=build_dir, BINARY=binary,
                               binary_version=lambda _: "0.173.0", build=calls.append),
                    patch("subprocess.check_output", return_value=f"{published}\n"),
                ):
                    update()
                self.assertEqual(calls, [f"rust-v{published}"] if expected else [])

    def test_failed_update_keeps_the_installed_binary_and_records_check(self):
        update = runpy.run_path(str(LAUNCHER))["update"]
        with tempfile.TemporaryDirectory() as directory:
            build_dir = Path(directory)
            binary = build_dir / "codex"
            binary.write_bytes(b"working Codex")

            def fail_build(tag):
                raise RuntimeError(f"Unsupported patch for {tag}")

            with (
                patch.dict(update.__globals__, BUILD=build_dir, BINARY=binary,
                           binary_version=lambda _: "0.173.0", build=fail_build),
                patch("subprocess.check_output", return_value="0.179.0\n") as npm,
            ):
                with self.assertRaisesRegex(RuntimeError, "Unsupported patch"):
                    update()
                update(background=True)
                self.assertEqual(npm.call_count, 1)
            self.assertEqual(binary.read_bytes(), b"working Codex")

    def test_build_takes_the_newer_of_the_tested_and_the_installed_release(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        for installed, expected in ((None, TAG), ("0.1.0", TAG), ("999.0.0", "rust-v999.0.0")):
            with (
                self.subTest(installed=installed), tempfile.TemporaryDirectory() as directory,
                patch.dict(build.__globals__, BUILD=Path(directory), rust_cargo=lambda: "cargo",
                           installed_version=lambda: installed),
                patch("shutil.which", return_value="git"),
                patch("subprocess.run", side_effect=ConnectionError) as clone,
            ):
                with self.assertRaises(ConnectionError):
                    build()
                self.assertIn(expected, clone.call_args.args[0])

    def test_build_refreshes_release_lockfile_before_locked_build(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / f"source-{TAG}" / "codex-rs"
            workspace.mkdir(parents=True)
            lockfile = workspace / "Cargo.lock"
            lockfile.write_text('version = "0.0.0"\n')
            binary = native / "codex"

            def run_cargo(command, *, cwd=None, check, env=None):
                self.assertTrue(check)
                self.assertEqual(cwd, workspace)
                self.assertEqual((env or {}).get("CARGO_NET_GIT_FETCH_WITH_CLI"), "true")
                if command[1:] == ["update", "--workspace"]:
                    lockfile.write_text(LOCKFILE)
                    return
                self.assertEqual(command[1], "build")
                self.assertIn("--locked", command)
                self.assertEqual(
                    lockfile.read_text(), LOCKFILE,
                    "The launcher attempted a locked build with the stale release lockfile.",
                )
                target = command[command.index("--target-dir") + 1]
                executable = Path(target) / "release" / "codex"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"built codex")

            with (
                patch.dict(
                    build.__globals__,
                    BUILD=native,
                    BINARY=binary,
                    rust_cargo=lambda: "cargo",
                    apply_patch=lambda git, source: None,
                    official_program=fetch_program,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", side_effect=tool_output),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"built codex")
            for name in panel.HELPERS:
                self.assertEqual((native / name).read_text(), TAG)

    def test_script_host_of_the_same_release_is_fetched(self):
        official_program = runpy.run_path(str(LAUNCHER))["official_program"]
        for system, machine, name in (
            ("Darwin", "arm64", "codex-code-mode-host-aarch64-apple-darwin"),
            ("Linux", "x86_64", "codex-code-mode-host-x86_64-unknown-linux-musl"),
            ("Windows", "AMD64", "codex-code-mode-host-x86_64-pc-windows-msvc.exe"),
            ("Windows", "ARM64", "codex-code-mode-host-aarch64-pc-windows-msvc.exe"),
        ):
            for packed in (name, "something-else"):
                commands = []

                def run(command, **_):
                    commands.append([str(part) for part in command])
                    if command[0] == "curl":
                        with tarfile.open(command[command.index("-o") + 1], "w:gz") as archive:
                            member = tarfile.TarInfo(packed)
                            member.size = 4
                            archive.addfile(member, BytesIO(b"host"))

                with (
                    self.subTest(name=name, packed=packed), tempfile.TemporaryDirectory() as directory,
                    patch("platform.system", return_value=system), patch("platform.machine", return_value=machine),
                    patch("subprocess.run", side_effect=run),
                ):
                    if packed != name:
                        with self.assertRaisesRegex(RuntimeError, name):
                            official_program("codex-code-mode-host", TAG, Path(directory))
                        continue
                    host = official_program("codex-code-mode-host", TAG, Path(directory))
                    self.assertIn(f"https://github.com/openai/codex/releases/download/{TAG}/{name}.tar.gz", commands[0])
                    self.assertEqual(commands[1], [str(host), "--help"])
                    self.assertEqual((host.stem, host.read_bytes()), ("codex-code-mode-host", b"host"))
                    self.assertTrue(os.access(host, os.X_OK))

    def test_build_skips_workspace_update_when_lockfile_already_synced_and_sets_fast_defaults(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / f"source-{TAG}" / "codex-rs"
            workspace.mkdir(parents=True)
            lockfile = workspace / "Cargo.lock"
            lockfile.write_text(LOCKFILE)
            binary = native / "codex"
            commands = []
            captured_env = {}

            def run_cargo(command, *, cwd=None, check, env=None):
                self.assertTrue(check)
                commands.append(command[1:])
                captured_env.update(env or {})
                target = command[command.index("--target-dir") + 1]
                executable = Path(target) / "release" / "codex"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"fast built codex")

            with (
                patch.dict(
                    build.__globals__,
                    BUILD=native,
                    BINARY=binary,
                    rust_cargo=lambda: "cargo",
                    apply_patch=lambda git, source: None,
                    official_program=fetch_program,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", side_effect=tool_output),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertNotIn(["update", "--workspace"], commands)
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_LTO"), "off")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_CODEGEN_UNITS"), "16")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_DEBUG"), "0")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_STRIP"), "symbols")
            self.assertEqual(captured_env.get("CARGO_INCREMENTAL"), "1")
            if tests.WINDOWS:
                settings = Path(captured_env["XDG_CONFIG_HOME"], "git", "config")
                longpaths = subprocess.run(["git", "config", "--file", settings, "core.longpaths"], capture_output=True, text=True)
                self.assertEqual(longpaths.stdout, "true\n")
            self.assertEqual(binary.read_bytes(), b"fast built codex")

    def test_low_memory_mac_caps_parallel_cargo_jobs_at_four(self):
        apply_defaults = runpy.run_path(str(LAUNCHER))["apply_fast_build_defaults"]
        with patch("os.sysconf", create=True, side_effect=lambda name: 4096 if name == "SC_PAGE_SIZE" else 2 * 1024 ** 2):
            off_env = {}
            apply_defaults(off_env)
            self.assertEqual(off_env["CARGO_BUILD_JOBS"], "4")

            lto_env = {"CARGO_PROFILE_RELEASE_LTO": "thin"}
            apply_defaults(lto_env)
            self.assertEqual(lto_env["CARGO_BUILD_JOBS"], "1")

            override_env = {"CARGO_BUILD_JOBS": "6"}
            apply_defaults(override_env)
            self.assertEqual(override_env["CARGO_BUILD_JOBS"], "6")

    def test_build_diagnostic_identifies_missing_rust(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, PROGRAM, "build"],
                env={**os.environ, **tests.home(directory), "PATH": directory},
                capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("rustup", result.stderr)

    def test_codex_gets_its_arguments_as_they_are(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "codex"
            for typed, passed in (
                ([], []), (["codex"], []), (["codex", "--help"], ["--help"]), (["codex", "codex"], ["codex"]),
                (["codex", "-C", "/path with spaces", "exec", "--", "usage"], ["-C", "/path with spaces", "exec", "--", "usage"]),
            ):
                with (
                    self.subTest(typed=typed), patch.object(panel, "BINARY", binary), patch.object(sys, "argv", ["orchestra", *typed]),
                    patch.object(panel, "start_background_update"), patch("core.system.become") as become,
                ):
                    binary.touch()
                    main()
                    become.assert_called_once_with(binary, passed)
                    binary.unlink()
                    with self.assertRaisesRegex(RuntimeError, "orchestra build"):
                        main()

    def test_each_command_starts_its_own_work(self):
        for typed, function, arguments in (
            (["build"], "build", ()), (["test"], "run_panel_tests", ()),
            (["update"], "update", (False,)), (["update", "--background"], "update", (True,)),
        ):
            with (self.subTest(typed=typed), patch.object(sys, "argv", ["orchestra", *typed]),
                  patch.object(panel, function) as work):
                main()
                work.assert_called_once_with(*arguments)

    def test_background_update_starts_this_program(self):
        with tempfile.TemporaryDirectory() as directory:
            with (patch.object(panel, "BUILD", Path(directory)), patch.object(panel, "update_is_recent", return_value=False),
                  patch("subprocess.Popen") as start):
                panel.start_background_update()
        self.assertEqual(start.call_args.args[0], [sys.executable, str(PROGRAM), "update", "--background"])
        self.assertTrue(PROGRAM.is_file())

    def test_failed_tool_is_reported_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            home, tools = Path(directory) / "home", Path(directory) / "bin"
            for folder in (home, tools):
                folder.mkdir()
            copy = Path(directory) / "copy"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "tests", "benchmark"))
            for name in ("cargo", "rustup", "git"):
                tests.program(tools / name, "import sys; sys.exit(7)")
            result = subprocess.run([sys.executable, copy / "orchestra", "build"], capture_output=True, text=True,
                                    env={**os.environ, **tests.home(home), "PATH": str(tools)})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertRegex(result.stderr, r"^Hata  .*exit status 7")

    def test_only_an_interactive_start_looks_for_updates(self):
        launcher = runpy.run_path(str(LAUNCHER))
        calls = []
        with (
            patch.dict(launcher["launch"].__globals__, start_background_update=lambda: calls.append(True)),
            patch("core.system.become") as become,
            patch.object(Path, "is_file", return_value=True),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
        ):
            launcher["launch"]([])
            self.assertEqual(len(calls), 1)
            for skipped_args in (["--version"], ["--help"]):
                launcher["launch"](skipped_args)
            self.assertEqual(len(calls), 1)
            self.assertEqual(become.call_count, 3)

    def test_build_cleans_up_temp_source_and_target_after_install(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / f"source-{TAG}" / "codex-rs"
            workspace.mkdir(parents=True)
            (workspace / "Cargo.lock").write_text(LOCKFILE)
            old_source = native / "source-rust-v0.170.0"
            old_source.mkdir()
            checked = native / "update.checked"
            checked.touch()
            binary = native / "codex"

            def run_cargo(command, *, cwd=None, check, env=None):
                target = command[command.index("--target-dir") + 1]
                executable = Path(target) / "release" / "codex"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"built codex")

            with (
                patch.dict(
                    build.__globals__,
                    BUILD=native,
                    BINARY=binary,
                    rust_cargo=lambda: "cargo",
                    apply_patch=lambda git, source: None,
                    official_program=fetch_program,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", side_effect=tool_output),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"built codex")
            self.assertTrue((native / "build.lock").is_file())
            self.assertTrue(checked.is_file())
            self.assertFalse((native / "target").exists())
            self.assertFalse((native / f"source-{TAG}").exists())
            self.assertFalse(old_source.exists())

    def test_build_preserves_cache_when_keep_env_is_set(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / f"source-{TAG}" / "codex-rs"
            workspace.mkdir(parents=True)
            (workspace / "Cargo.lock").write_text(LOCKFILE)
            binary = native / "codex"

            def run_cargo(command, *, cwd=None, check, env=None):
                target = command[command.index("--target-dir") + 1]
                executable = Path(target) / "release" / "codex"
                executable.parent.mkdir(parents=True)
                executable.write_bytes(b"cached codex")

            with (
                patch.dict(
                    build.__globals__,
                    BUILD=native,
                    BINARY=binary,
                    rust_cargo=lambda: "cargo",
                    apply_patch=lambda git, source: None,
                    official_program=fetch_program,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {"ORCHESTRA_KEEP_BUILD_CACHE": "1"}, clear=True),
                patch("subprocess.check_output", side_effect=tool_output),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"cached codex")
            self.assertTrue((native / "target").is_dir())
            self.assertTrue((native / f"source-{TAG}").is_dir())


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.launcher = runpy.run_path(str(LAUNCHER))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name)
        self.upstream = {relative: "\n".join(before for before, _ in rules)
                         for relative, rules in self.launcher["PATCHES"].items()}
        for relative, content in {**self.upstream, "codex-rs/Cargo.lock": "released\n", "README.md": "Codex\n"}.items():
            path = self.source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, newline="\n")
        self.commit()

    def commit(self):
        for command in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "."], ["commit", "-q", "--no-verify", "-m", "release"]):
            subprocess.run(["git", "-C", self.source, "-c", "user.name=t", "-c", "user.email=t@localhost",
                            "-c", "commit.gpgsign=false", *command], check=True)

    def apply(self):
        self.launcher["apply_patch"]("git", self.source)
        return {path.relative_to(self.source).as_posix(): path.read_text()
                for path in self.source.rglob("*") if path.is_file() and ".git" not in path.parts}

    def test_every_patch_and_panel_source_is_installed(self):
        files = self.apply()
        for relative, rules in self.launcher["PATCHES"].items():
            for _, after in rules:
                self.assertEqual(files[relative].count(after), 1, relative)
        for relative, origin in self.launcher["NEW_FILES"].items():
            self.assertEqual(files[relative], origin.read_text())
        dispatch = files["codex-rs/tui/src/chatwidget/slash_dispatch.rs"]
        self.assertIn("self.open_orchestra_panel(/*request*/ None);", dispatch)
        self.assertIn("self.open_orchestra_panel(Some(message.text));", dispatch)
        self.assertNotIn('insert_str("$orchestra ")', dispatch)
        event_dispatch = files["codex-rs/tui/src/app/event_dispatch.rs"]
        self.assertIn("pause_orchestra_on_model_choice(&event, from_model_picker);", event_dispatch)

    def test_panel_functions_used_by_the_patches_exist(self):
        panel = "".join(origin.read_text() for origin in self.launcher["NEW_FILES"].values())
        patched = "".join(after for rules in self.launcher["PATCHES"].values() for _, after in rules)
        used = set(re.findall(r"(?:\.(?=\w*orchestra)|orchestra_panel::)(\w+)\(", patched))
        self.assertGreater(len(used), 2)
        self.assertEqual({name for name in used if f"fn {name}(" not in panel}, set())

    def test_second_run_writes_nothing(self):
        files = self.apply()
        for path in self.source.rglob("*.rs"):
            os.utime(path, (1, 1))
        self.assertEqual(self.apply(), files)
        self.assertEqual({path.stat().st_mtime for path in self.source.rglob("*.rs")}, {1})

    def test_older_patches_in_a_kept_source_are_replaced(self):
        """An interrupted build keeps its source folder, and an update may then bring other patches."""
        expected = self.apply()
        for relative, content in self.upstream.items():
            # The old patch leaves the text that the new one looks for in place.
            (self.source / relative).write_text(content + "\nself.renamed_since_then();\n")
        (self.source / "README.md").write_text("patched by an older version\n")
        (self.source / "codex-rs/Cargo.lock").write_text("refreshed\n")
        self.assertEqual(self.apply(), {**expected, "codex-rs/Cargo.lock": "refreshed\n"})

    def test_unknown_source_layout_is_rejected_before_patching(self):
        *_, last = self.upstream
        (self.source / last).write_text("unexpected upstream file")
        self.commit()
        with self.assertRaisesRegex(RuntimeError, re.escape(last)):
            self.apply()
        for relative, content in self.upstream.items():
            self.assertEqual((self.source / relative).read_text(), content if relative != last else "unexpected upstream file")
