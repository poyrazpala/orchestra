"""Build and launch a local Codex with a native /orchestra command."""

from contextlib import contextmanager
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import time

from core import system


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "orchestra"
BUILD = ROOT / ".orchestra" / "native"
BINARY = BUILD / f"codex{system.EXE}"
TAG = "rust-v0.180.0"  # The release the patches below were written for and tested with.
UPSTREAM = "https://github.com/openai/codex.git"
RELEASES = "https://github.com/openai/codex/releases/download"
# Programs of the official release that Codex looks for next to itself. The first one runs the scripts of newer
# models, which cannot run any command without it. It contains the V8 engine, which takes hours to compile. The
# others are the sandbox of Windows. Orchestra changes nothing in them.
HELPERS = ("codex-code-mode-host", *(("codex-command-runner", "codex-windows-sandbox-setup") if system.WINDOWS else ()))
UPDATE_INTERVAL = 24 * 60 * 60
PATCHES = {
    "codex-rs/tui/src/slash_command.rs": (
        ("    Skills,\n", "    Skills,\n    Orchestra,\n"),
        (
            "            SlashCommand::Skills =>",
            '            SlashCommand::Orchestra => "open the Orchestra panel to manage role assignments",\n'
            "            SlashCommand::Skills =>",
        ),
        (
            "                | SlashCommand::Plan\n                | SlashCommand::Goal",
            "                | SlashCommand::Plan\n                | SlashCommand::Orchestra\n"
            "                | SlashCommand::Goal",
        ),
        (
            "            | SlashCommand::Import",
            "            | SlashCommand::Orchestra\n"
            "            | SlashCommand::Import",
        ),
        (
            "    #[test]\n    fn stop_command_is_canonical_name()",
            """    #[test]
    fn orchestra_is_available_in_the_slash_menu_with_arguments() {
        let command = SlashCommand::Orchestra;
        assert_eq!(SlashCommand::from_str("orchestra"), Ok(command));
        assert!(command.supports_inline_args());
        assert!(super::built_in_slash_commands().contains(&("orchestra", command)));
    }

    #[test]
    fn stop_command_is_canonical_name()""",
        ),
    ),
    "codex-rs/tui/src/chatwidget/slash_dispatch.rs": (
        (
            "            SlashCommand::Skills => {",
            """            SlashCommand::Orchestra => {
                self.open_orchestra_panel(/*request*/ None);
            }
            SlashCommand::Skills => {""",
        ),
        (
            "            SlashCommand::Plan if !trimmed.is_empty() => {",
            """            SlashCommand::Orchestra => {
                // Consume the staged submission so attachments do not leak into the next turn;
                // the panel carries the request text into the selected flow.
                let message = self.prepared_inline_user_message(
                    args,
                    text_elements,
                    local_images,
                    remote_image_urls,
                    mention_bindings,
                    source,
                );
                self.open_orchestra_panel(Some(message.text));
            }
            SlashCommand::Plan if !trimmed.is_empty() => {""",
        ),
        (
            "            | SlashCommand::Skills\n            | SlashCommand::Import",
            "            | SlashCommand::Skills\n            | SlashCommand::Orchestra\n"
            "            | SlashCommand::Import",
        ),
    ),
    "codex-rs/tui/src/chatwidget/input_submission.rs": (
        (
            "        let effective_mode = self.effective_collaboration_mode();",
            """        if matches!(source, UserMessageSource::Prompt | UserMessageSource::StartupPrompt) {
            self.add_orchestra_context(&text, &mut items);
        }
        let effective_mode = self.effective_collaboration_mode();""",
        ),
    ),
    "codex-rs/tui/src/chatwidget/session_flow.rs": (
        (
            "        let effort = self.effective_reasoning_effort();",
            """        let mut session = session;
        if display != SessionConfiguredDisplay::SideConversation {
            self.open_with_orchestra_chief(&mut session.model, &mut session.reasoning_effort);
        }
        let effort = self.effective_reasoning_effort();""",
        ),
        (
            "        self.current_rollout_path = rollout_path;",
            "        self.forget_orchestra_context();\n        self.current_rollout_path = rollout_path;",
        ),
    ),
    "codex-rs/tui/src/chatwidget/protocol.rs": (
        (
            """            TurnStatus::Interrupted => {
                if replay_kind.is_none() {
""",
            """            TurnStatus::Interrupted => {
                if replay_kind.is_none() {
                    self.stop_orchestra_agents(&notification.turn.id);
""",
        ),
    ),
    "codex-rs/tui/src/chatwidget/compaction.rs": (
        (
            '        let mut message = "Context compacted".to_string();',
            """        if !from_replay {
            self.forget_orchestra_context();
        }
        let mut message = "Context compacted".to_string();""",
        ),
    ),
    "codex-rs/tui/src/app_server_session.rs": (
        (
            "    let model = launch.model.take();",
            """    crate::chatwidget::orchestra_panel::start_with_chief(
        config,
        thread_params_mode,
        &mut launch.model,
        &mut launch.effort,
    );
    let model = launch.model.take();""",
        ),
    ),
    "codex-rs/tui/src/chatwidget.rs": (
        ("mod review_popups;\n", "mod review_popups;\npub(crate) mod orchestra_panel;\n"),
    ),
    "codex-rs/tui/src/chatwidget/tests.rs": (
        (
            "mod review_mode;\n",
            'mod review_mode;\n#[path = "tests/orchestra_panel_tests.rs"]\nmod orchestra_panel_tests;\n',
        ),
    ),
    "codex-rs/tui/src/app_event.rs": (
        (
            "    /// Open the custom prompt option from the review popup.\n    OpenReviewCustomPrompt,\n",
            "    /// Open the custom prompt option from the review popup.\n    OpenReviewCustomPrompt,\n\n"
            "    /// Selection or cancellation from the `/orchestra` panel.\n"
            "    OrchestraPanel(crate::chatwidget::orchestra_panel::OrchestraPanelEvent),\n",
        ),
    ),
    "codex-rs/tui/src/app/event_dispatch.rs": (
        (
            "        let event = match event {\n"
            "            AppEvent::ScopedModelPicker { backend, thread_id, event } => {\n"
            "                if backend != app_server.backend_id()\n"
            "                    || thread_id != self.chat_widget.thread_id()\n"
            "                    || self.chat_widget.model_catalog().provider_may_have_changed()\n"
            "                {\n"
            "                    return Ok(AppRunControl::Continue);\n"
            "                }\n"
            "                *event\n"
            "            }\n"
            "            event => event,\n"
            "        };\n"
            "\n"
            "        let (event, sparkle_model) = match event {\n"
            "            AppEvent::AstraSelectedFromModelPicker {\n"
            "                thread_id,\n"
            "                model,\n"
            "                action,\n"
            "            } => {\n"
            "                let should_offer = self.chat_widget.current_model() != model\n"
            "                    && self.chat_widget.sparkle_thread_for_picker_action(&model) == Some(thread_id);\n"
            "                let next_event = action.into_app_event(model.clone());\n"
            "                (next_event, should_offer.then_some(model))\n"
            "            }\n"
            "            event => (event, None),\n"
            "        };\n",
            "        let mut from_model_picker = false;\n"
            "        let event = match event {\n"
            "            AppEvent::ScopedModelPicker { backend, thread_id, event } => {\n"
            "                if backend != app_server.backend_id()\n"
            "                    || thread_id != self.chat_widget.thread_id()\n"
            "                    || self.chat_widget.model_catalog().provider_may_have_changed()\n"
            "                {\n"
            "                    return Ok(AppRunControl::Continue);\n"
            "                }\n"
            "                from_model_picker = true;\n"
            "                *event\n"
            "            }\n"
            "            event => event,\n"
            "        };\n"
            "\n"
            "        let (event, sparkle_model) = match event {\n"
            "            AppEvent::AstraSelectedFromModelPicker {\n"
            "                thread_id,\n"
            "                model,\n"
            "                action,\n"
            "            } => {\n"
            "                let should_offer = self.chat_widget.current_model() != model\n"
            "                    && self.chat_widget.sparkle_thread_for_picker_action(&model) == Some(thread_id);\n"
            "                let next_event = action.into_app_event(model.clone());\n"
            "                (next_event, should_offer.then_some(model))\n"
            "            }\n"
            "            event => (event, None),\n"
            "        };\n"
            "        self.chat_widget.pause_orchestra_on_model_choice(&event, from_model_picker);\n",
        ),
        (
            "            AppEvent::OpenReviewCustomPrompt => {\n"
            "                self.chat_widget.show_review_custom_prompt();\n"
            "            }\n",
            "            AppEvent::OpenReviewCustomPrompt => {\n"
            "                self.chat_widget.show_review_custom_prompt();\n"
            "            }\n"
            "            AppEvent::OrchestraPanel(event) => {\n"
            "                self.chat_widget.handle_orchestra_panel_event(event);\n"
            "            }\n",
        ),
    ),
}
# Repository files copied into the Codex source tree, keyed by their upstream destination.
NATIVE = ROOT / "native"
NEW_FILES = {
    "codex-rs/tui/src/chatwidget/orchestra_panel.rs": NATIVE / "orchestra_panel.rs",
    "codex-rs/tui/src/chatwidget/orchestra_panel_chief.rs": NATIVE / "orchestra_panel_chief.rs",
    "codex-rs/tui/src/chatwidget/orchestra_chief_rules.md": NATIVE / "orchestra_chief_rules.md",
    "codex-rs/tui/src/chatwidget/orchestra_media_rules.md": NATIVE / "orchestra_media_rules.md",
    "codex-rs/tui/src/chatwidget/orchestra_panel_guides.rs": NATIVE / "orchestra_panel_guides.rs",
    "codex-rs/tui/src/chatwidget/orchestra_panel_sets.rs": NATIVE / "orchestra_panel_sets.rs",
    "codex-rs/tui/src/chatwidget/tests/orchestra_panel_tests.rs": NATIVE / "orchestra_panel_tests.rs",
    "codex-rs/tui/src/chatwidget/tests/orchestra_panel_chief_tests.rs": NATIVE / "orchestra_panel_chief_tests.rs",
    "codex-rs/tui/src/chatwidget/tests/orchestra_panel_sets_tests.rs": NATIVE / "orchestra_panel_sets_tests.rs",
}


def apply_patch(git, source):
    """Write the patched files. Patches start from the upstream text, so older ones never remain."""
    def run_git(*args):
        return subprocess.check_output([git, "-C", source, *args], encoding="utf-8")

    updates = {}
    for relative, rules in PATCHES.items():
        revised = run_git("show", f"HEAD:{relative}")
        for before, after in rules:
            if revised.count(before) != 1:
                raise RuntimeError(f"Codex kaynak düzeni beklenenden farklı. {relative}")
            revised = revised.replace(before, after, 1)
        updates[relative] = revised
    for relative, origin in NEW_FILES.items():
        updates[relative] = origin.read_text(encoding="utf-8")
    for relative in run_git("diff", "--name-only", "HEAD").splitlines():
        if relative not in updates and relative != "codex-rs/Cargo.lock":
            updates[relative] = run_git("show", f"HEAD:{relative}")
    for relative, content in updates.items():
        path = source / relative
        # Cargo compiles a file again when it is written, even with the same content.
        if not path.is_file() or path.read_text(encoding="utf-8") != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")


def rust_cargo():
    cargo = shutil.which("cargo")
    rustup = shutil.which("rustup")
    if cargo and rustup:
        return cargo
    user_cargo = Path.home() / ".cargo" / "bin" / f"cargo{system.EXE}"
    if user_cargo.is_file() and user_cargo.with_name(f"rustup{system.EXE}").is_file():
        return str(user_cargo)
    raise RuntimeError(
        "Rust derleme araçları bulunamadı. https://rustup.rs üzerinden rustup kurup "
        "orchestra build komutunu tekrar çalıştır."
    )


def lockfile_needs_refresh(lockfile, tag=TAG):
    if not lockfile.is_file():
        return True
    content = lockfile.read_text(encoding="utf-8")
    release_version = tag.removeprefix("rust-v")
    return (
        f'version = "{release_version}"' not in content
        or 'name = "codex-cli"\nversion = "0.0.0"' in content
    )


def apply_fast_build_defaults(cargo_env):
    # Match upstream's Git fetcher for nested native-library submodules.
    cargo_env.setdefault("CARGO_NET_GIT_FETCH_WITH_CLI", "true")
    # Disable whole-program ThinLTO and debug tables by default so local incremental
    # rebuilds only recompile changed crates instead of re-optimizing the entire graph.
    cargo_env.setdefault("CARGO_PROFILE_RELEASE_LTO", "off")
    cargo_env.setdefault("CARGO_PROFILE_RELEASE_CODEGEN_UNITS", "16")
    cargo_env.setdefault("CARGO_PROFILE_RELEASE_DEBUG", "0")
    cargo_env.setdefault("CARGO_PROFILE_RELEASE_STRIP", "symbols")
    cargo_env.setdefault("CARGO_PROFILE_DEV_DEBUG", "0")
    cargo_env.setdefault("CARGO_INCREMENTAL", "1")
    try:
        ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        ram_bytes = 0
    if 0 < ram_bytes <= 12 * 1024 ** 3:
        # Cap parallel rustc processes on <=12 GB Macs (1 when LTO is active, 4 otherwise).
        low_mem_jobs = "4" if cargo_env.get("CARGO_PROFILE_RELEASE_LTO") in {"off", "false"} else "1"
        cargo_env.setdefault("CARGO_BUILD_JOBS", low_mem_jobs)


def cleanup_build_artifacts(build_dir):
    if os.environ.get("ORCHESTRA_KEEP_BUILD_CACHE") == "1":
        return
    for entry in build_dir.iterdir():
        if entry.is_dir() and not entry.is_symlink() and (
            entry.name in ("target", "source")
            or entry.name.startswith(("source-", "clone-", "install-"))
        ):
            system.delete_folder(entry)


@contextmanager
def patched_source(tag=None):
    """Lock the build folder and yield the tag, cargo, its environment and the patched workspace."""
    cargo = rust_cargo()
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Kaynak kodu almak için git gerekli.")
    BUILD.mkdir(parents=True, exist_ok=True)
    with (BUILD / "build.lock").open("ab") as lock:
        system.lock(lock)
        if tag is None:
            versions = filter(None, (TAG.removeprefix("rust-v"), installed_version()))
            tag = f"rust-v{max(versions, key=stable_version)}"
        source = BUILD / f"source-{tag}"
        if not source.exists():
            with TemporaryDirectory(dir=BUILD, prefix="clone-") as staging:
                checkout = Path(staging) / "source"
                # Git for Windows would change line ends and refuse long paths.
                subprocess.run([git, "clone", "-c", "core.autocrlf=false", "-c", "core.longpaths=true",
                                "--depth", "1", "--branch", tag, UPSTREAM, checkout], check=True)
                checkout.rename(source)
        head = subprocess.check_output([git, "-C", source, "rev-parse", "HEAD"], text=True).strip()
        tagged = subprocess.check_output(
            [git, "-C", source, "rev-parse", f"{tag}^{{commit}}"], text=True,
        ).strip()
        if head != tagged:
            raise RuntimeError(f"Yerel Codex kaynak kodu {tag} sürümüyle eşleşmiyor.")
        apply_patch(git, source)
        workspace = source / "codex-rs"
        cargo_env = os.environ.copy()
        apply_fast_build_defaults(cargo_env)
        if system.WINDOWS:
            # Cargo accepts long paths only if a settings file of Git allows them. The user's own file stays as it is.
            settings = BUILD / "git" / "config"
            settings.parent.mkdir(exist_ok=True)
            settings.write_text("[core]\nlongpaths = true\n", encoding="utf-8")
            cargo_env["XDG_CONFIG_HOME"] = str(BUILD)
        if lockfile_needs_refresh(workspace / "Cargo.lock", tag):
            # Upstream release tags bump workspace versions without updating Cargo.lock.
            subprocess.run([cargo, "update", "--workspace"], cwd=workspace, env=cargo_env, check=True)
        yield tag, cargo, cargo_env, workspace


def run_panel_tests():
    with patched_source() as (_, cargo, cargo_env, workspace):
        # The test of a side chat needs more than the usual 2 MB on Windows.
        cargo_env.setdefault("RUST_MIN_STACK", str(8 * 1024 ** 2))
        subprocess.run(
            [cargo, "test", "--locked", "--target-dir", BUILD / "target", "-p", "codex-tui", "--lib", "orchestra"],
            cwd=workspace, env=cargo_env, check=True,
        )
    print("Derleme önbelleği korundu. orchestra build bitince siler.")


def official_program(name, tag, folder):
    """Fetch one of the HELPERS from the official release of the same version."""
    system_name = {"Darwin": "apple-darwin", "Linux": "unknown-linux-musl",
                   "Windows": "pc-windows-msvc.exe"}.get(platform.system())
    machine = {"arm64": "aarch64", "ARM64": "aarch64", "AMD64": "x86_64"}.get(platform.machine(), platform.machine())
    packed = f"{name}-{machine}-{system_name}"
    archive, program = folder / f"{packed}.tar.gz", folder / f"{name}{system.EXE}"
    subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "-o", archive, f"{RELEASES}/{tag}/{packed}.tar.gz"], check=True,
    )
    try:
        with tarfile.open(archive) as files, program.open("wb") as copy:
            shutil.copyfileobj(files.extractfile(packed), copy)
    except (KeyError, tarfile.TarError) as error:
        raise RuntimeError(f"{packed} indirilen arşivden çıkarılamadı. {error}") from error
    program.chmod(0o755)
    if name == HELPERS[0]:  # The others have no --help and would start their work.
        subprocess.run([program, "--help"], stdout=subprocess.DEVNULL, timeout=10, check=True)
    return program


def build(tag=None):
    with patched_source(tag) as (tag, cargo, cargo_env, workspace):
        target = BUILD / "target"
        with TemporaryDirectory(dir=BUILD, prefix="install-") as staging:
            # Before the compiler, which takes much longer.
            helpers = [official_program(name, tag, Path(staging)) for name in HELPERS]
            subprocess.run(
                [cargo, "build", "--locked", "--release", "--target-dir", target,
                 "-p", "codex-cli", "--bin", "codex"],
                cwd=workspace,
                env=cargo_env,
                check=True,
            )
            binary = Path(staging) / BINARY.name
            shutil.copy2(target / "release" / BINARY.name, binary)
            if binary_version(binary) != tag.removeprefix("rust-v"):
                raise RuntimeError(f"Derlenen Codex, beklenen {tag} sürümünü bildirmedi.")
            for program in (*helpers, binary):
                system.replace_program(program, BINARY.with_name(program.name))
        cleanup_build_artifacts(BUILD)
    print(f"Kuruldu. {BINARY}", flush=True)
    print("Başlatmak için orchestra")


def binary_version(binary):
    output = subprocess.check_output([binary, "--version"], text=True, timeout=10)
    return output.strip().removeprefix("codex-cli ")


def installed_version():
    """Stable version of the installed build. None if it is missing or no longer runs."""
    try:
        version = binary_version(BINARY)
        stable_version(version)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return None
    return version


def stable_version(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise RuntimeError(f"Kararlı Codex sürümü doğrulanamadı. {version}")
    return tuple(map(int, version.split(".")))


def update(background=False):
    BUILD.mkdir(parents=True, exist_ok=True)
    checked_at = BUILD / "update.checked"
    with (BUILD / "update.lock").open("ab") as lock:
        try:
            system.lock(lock, wait=False)
        except BlockingIOError:
            print("Orchestra güncellemesi zaten çalışıyor.")
            return
        if background and update_is_recent(checked_at):
            return
        checked_at.touch()
        latest = subprocess.check_output(
            [shutil.which("npm") or "npm", "view", "@openai/codex@latest", "version", "--fetch-retries=0",
             "--fetch-timeout=10000"], text=True, timeout=20,
        ).strip()
        latest_version = stable_version(latest)
        installed = installed_version()
        if installed and stable_version(installed) >= latest_version:
            print(f"Orchestra güncel. Codex {installed}")
            return
        print(f"Orchestra için Codex {latest} derleniyor.", flush=True)
        build(f"rust-v{latest}")


def update_is_recent(checked_at):
    try:
        checked_time = checked_at.stat().st_mtime
    except FileNotFoundError:
        return False
    official_cli = shutil.which("codex")
    if official_cli:
        try:
            path = Path(official_cli)
            if path.resolve() not in {BINARY.resolve(), PROGRAM}:
                if max(path.lstat().st_mtime, path.stat().st_mtime) > checked_time:
                    return False
        except OSError:
            pass
    return time.time() - checked_time < UPDATE_INTERVAL


def start_background_update():
    if update_is_recent(BUILD / "update.checked"):
        return
    try:
        BUILD.mkdir(parents=True, exist_ok=True)
        with (BUILD / "update.log").open("ab") as log:
            subprocess.Popen(
                [sys.executable, str(PROGRAM), "update", "--background"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, **system.BACKGROUND,
            )
    except OSError as error:
        print(f"Orchestra güncelleme kontrolü başlatılamadı. {error}", file=sys.stderr)


def launch(args):
    """Become Codex. It gets the arguments as they are."""
    if not BINARY.is_file():
        raise RuntimeError("Yerel Codex henüz derlenmedi. orchestra build")
    if sys.stdin.isatty() and sys.stdout.isatty() and args not in (["--version"], ["-V"], ["--help"], ["-h"]):
        start_background_update()
    return system.become(BINARY, args)
