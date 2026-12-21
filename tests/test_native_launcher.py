import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


LAUNCHER = Path(__file__).resolve().parents[1] / "codex-orchestra"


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
            with patch("shutil.which", return_value=str(LAUNCHER)):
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

    def test_build_refreshes_release_lockfile_before_locked_build(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / "source" / "codex-rs"
            workspace.mkdir(parents=True)
            lockfile = workspace / "Cargo.lock"
            lockfile.write_text('version = "0.0.0"\n')
            binary = native / "codex"

            def run_cargo(command, *, cwd=None, check, env=None):
                self.assertTrue(check)
                self.assertEqual(cwd, workspace)
                self.assertEqual((env or {}).get("CARGO_NET_GIT_FETCH_WITH_CLI"), "true")
                if command[1:] == ["update", "--workspace"]:
                    lockfile.write_text('version = "0.173.0"\n')
                    return
                self.assertEqual(command[1], "build")
                self.assertIn("--locked", command)
                self.assertEqual(
                    lockfile.read_text(), 'version = "0.173.0"\n',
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
                    apply_patch=lambda source: None,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", return_value="release-commit\n"),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"built codex")

    def test_build_skips_workspace_update_when_lockfile_already_synced_and_sets_fast_defaults(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / "source" / "codex-rs"
            workspace.mkdir(parents=True)
            lockfile = workspace / "Cargo.lock"
            lockfile.write_text('[[package]]\nname = "codex-cli"\nversion = "0.173.0"\n')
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
                    apply_patch=lambda source: None,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", return_value="release-commit\n"),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertNotIn(["update", "--workspace"], commands)
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_LTO"), "off")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_CODEGEN_UNITS"), "16")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_DEBUG"), "0")
            self.assertEqual(captured_env.get("CARGO_PROFILE_RELEASE_STRIP"), "symbols")
            self.assertEqual(captured_env.get("CARGO_INCREMENTAL"), "1")
            self.assertEqual(binary.read_bytes(), b"fast built codex")

    def test_low_memory_mac_caps_parallel_cargo_jobs_at_four(self):
        apply_defaults = runpy.run_path(str(LAUNCHER))["apply_fast_build_defaults"]
        with patch("os.sysconf", side_effect=lambda name: 4096 if name == "SC_PAGE_SIZE" else 2 * 1024 ** 2):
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
                [sys.executable, LAUNCHER, "--build"],
                env=dict(os.environ, PATH="/usr/bin:/bin", HOME=directory),
                capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("rustup", result.stderr)

    def test_forwarding_preserves_explicit_workspace_and_inline_arguments(self):
        launcher = runpy.run_path(str(LAUNCHER))
        with (
            patch.dict(launcher["launch"].__globals__, start_background_update=lambda: None),
            patch("os.execv") as execute,
            patch.object(Path, "is_file", return_value=True),
        ):
            launcher["launch"](["-C", "/path with spaces", "--no-alt-screen"])
        binary, arguments = execute.call_args.args
        self.assertEqual(arguments, [str(binary), "-C", "/path with spaces", "--no-alt-screen"])

    def test_launch_preserves_cwd_for_shell_entry_and_gates_background_updates(self):
        launcher = runpy.run_path(str(LAUNCHER))
        root = launcher["ROOT"]
        calls = []
        with (
            patch.dict(launcher["launch"].__globals__, start_background_update=lambda: calls.append(True)),
            patch("os.execv") as execute,
            patch.object(Path, "is_file", return_value=True),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
        ):
            launcher["launch"]([], preserve_cwd=True)
            binary, arguments = execute.call_args.args
            self.assertEqual(arguments, [str(binary)])
            self.assertEqual(len(calls), 1)

            launcher["launch"]([], preserve_cwd=False)
            binary, arguments = execute.call_args.args
            self.assertEqual(arguments, [str(binary), "-C", str(root)])
            self.assertEqual(len(calls), 2)

            for skipped_args in (["--version"], ["--help"]):
                launcher["launch"](skipped_args, preserve_cwd=True)
            self.assertEqual(len(calls), 2)

    def test_patch_installs_panel_sources_and_is_idempotent(self):
        launcher = runpy.run_path(str(LAUNCHER))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for relative, rules in launcher["PATCHES"].items():
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n".join(before for before, _ in rules))
            launcher["apply_patch"](source)
            patched = {relative: (source / relative).read_text() for relative in launcher["PATCHES"]}
            for relative, rules in launcher["PATCHES"].items():
                for _, after in rules:
                    self.assertEqual(patched[relative].count(after), 1, relative)
            for relative, origin in launcher["NEW_FILES"].items():
                self.assertEqual((source / relative).read_text(), origin.read_text())
            dispatch = patched["codex-rs/tui/src/chatwidget/slash_dispatch.rs"]
            self.assertIn("self.open_orchestra_panel(/*request*/ None);", dispatch)
            self.assertIn("self.open_orchestra_panel(Some(message.text));", dispatch)
            self.assertNotIn('insert_str("$orchestra ")', dispatch)
            event_dispatch = patched["codex-rs/tui/src/app/event_dispatch.rs"]
            self.assertIn("self.chat_widget.pause_orchestra_for_model_selection();", event_dispatch)
            launcher["apply_patch"](source)
            for relative in launcher["PATCHES"]:
                self.assertEqual((source / relative).read_text(), patched[relative])

    def test_patch_upgrades_the_existing_slash_description(self):
        launcher = runpy.run_path(str(LAUNCHER))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for relative, rules in launcher["PATCHES"].items():
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n".join(before for before, _ in rules))
            launcher["apply_patch"](source)

            path = source / launcher["SLASH_COMMAND_PATH"]
            patched = path.read_text()
            old_description = launcher["OLD_ORCHESTRA_DESCRIPTIONS"][0]
            path.write_text(patched.replace(
                "open the Orchestra panel to manage role assignments", old_description,
            ))
            launcher["apply_patch"](source)

            self.assertEqual(path.read_text(), patched)

    def test_build_resets_only_patched_files_when_replacing_older_patch(self):
        launcher = runpy.run_path(str(LAUNCHER))
        build = launcher["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / "source" / "codex-rs"
            workspace.mkdir(parents=True)
            binary = native / "codex"
            patch_attempts = []
            git_commands = []

            def fake_apply_patch(source):
                patch_attempts.append(source)
                if len(patch_attempts) == 1:
                    raise RuntimeError("stale patch")

            def run_command(command, *, cwd=None, check, env=None):
                self.assertTrue(check)
                if command[0] == "git":
                    git_commands.append(command[1:])
                    return
                if command[1:] == ["update", "--workspace"]:
                    return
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
                    apply_patch=fake_apply_patch,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", return_value="release-commit\n"),
                patch("subprocess.run", side_effect=run_command),
            ):
                build()
            self.assertEqual(len(patch_attempts), 2)
            self.assertEqual(
                git_commands,
                [["-C", native / "source", "checkout", "--", *launcher["PATCHES"]]],
            )

    def test_unknown_source_layout_is_rejected_before_patching(self):
        launcher = runpy.run_path(str(LAUNCHER))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            first, second, *_ = launcher["PATCHES"]
            first_path = source / first
            first_path.parent.mkdir(parents=True)
            original = "\n".join(before for before, _ in launcher["PATCHES"][first])
            first_path.write_text(original)
            (source / second).parent.mkdir(parents=True)
            (source / second).write_text("unexpected upstream file")
            with self.assertRaises(RuntimeError):
                launcher["apply_patch"](source)
            self.assertEqual(first_path.read_text(), original)

    def test_build_cleans_up_temp_source_and_target_after_install(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / "source" / "codex-rs"
            workspace.mkdir(parents=True)
            (workspace / "Cargo.lock").write_text('[[package]]\nname = "codex-cli"\nversion = "0.173.0"\n')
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
                    apply_patch=lambda source: None,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {}, clear=True),
                patch("subprocess.check_output", return_value="release-commit\n"),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"built codex")
            self.assertTrue((native / "build.lock").is_file())
            self.assertTrue(checked.is_file())
            self.assertFalse((native / "target").exists())
            self.assertFalse((native / "source").exists())
            self.assertFalse(old_source.exists())

    def test_build_preserves_cache_when_keep_env_is_set(self):
        build = runpy.run_path(str(LAUNCHER))["build"]
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory)
            workspace = native / "source" / "codex-rs"
            workspace.mkdir(parents=True)
            (workspace / "Cargo.lock").write_text('[[package]]\nname = "codex-cli"\nversion = "0.173.0"\n')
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
                    apply_patch=lambda source: None,
                ),
                patch("shutil.which", return_value="git"),
                patch.dict(os.environ, {"ORKESTRA_KEEP_BUILD_CACHE": "1"}, clear=True),
                patch("subprocess.check_output", return_value="release-commit\n"),
                patch("subprocess.run", side_effect=run_cargo),
            ):
                build()
            self.assertEqual(binary.read_bytes(), b"cached codex")
            self.assertTrue((native / "target").is_dir())
            self.assertTrue((native / "source").is_dir())
