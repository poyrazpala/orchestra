# Orchestra

Create a task plan from the terminal, assign a provider and model to each role or subtask, and collect the results in one place. Tasks run across **Codex CLI**, **Antigravity (`agy`)**, and **OpenCode (`opencode`)**.

## Quick Start

Clone the repository and run the commands below from the repository root (Python 3.10+ required):

- **Codex** tasks use the `codex` CLI signed in with your ChatGPT account.
- **Antigravity** tasks use the `agy` CLI signed in with your Antigravity account.
- **OpenCode** tasks use the `opencode` CLI (dedicated to the `execution` role, using the models available in your local `opencode models` catalog).

```sh
./orkestra plan plan.json 'Inspect the project and suggest priority improvements'
./orkestra models codex
./orkestra models antigravity
./orkestra models opencode
./orkestra configure plan.json
./orkestra run plan.json --dry-run
./orkestra run plan.json -j 2
```

- `plan` inspects the workspace read-only while breaking your goal into subtasks. It targets the current directory by default. Pass `--workspace DIR` to target another project. With `--role-models`, planner model precedence is `--model MODEL`, saved Codex `chief`, saved Codex `reasoning`, then `gpt-6.2-astra`. A saved Chief assignment is recorded in the plan's top-level `chief` field. Use `./orkestra new sample.json` to generate a starter plan.
- `configure` interactively edits each task's provider and model (press Enter to keep the current value).
- `run --dry-run` previews task routing, read/write mode, dependencies, and Antigravity file inputs without invoking any model.
- `run` saves task outputs and a `summary.json` under `.orkestra/runs/` next to the plan file. Pressing Ctrl-C or closing the terminal stops every running agent and marks the unfinished tasks as `interrupted`. If the plan specifies a Chief, each task result waits for Chief approval before dependent tasks can start or the result can be delivered. A rejection marks the task as failed and blocks its dependents. Retrying requires a new run.

## Native `/orchestra` Command in Codex

Build the patched local Codex CLI to get a native `/orchestra` TUI panel. On macOS this requires Git, npm, `rustup`, Xcode Command Line Tools, and internet access. The updater checks the official Codex CLI `latest` release, builds it with the Orchestra patch, and installs the verified binary under `.orkestra/native/codex`. Temporary upstream `source*` checkouts and Cargo `target/` build directories are removed automatically after the verified binary is installed (set `ORKESTRA_KEEP_BUILD_CACHE=1` to keep them during local development).

```sh
./codex-orchestra --update
./codex-orchestra
```

Interactive launches check for updates in the background once every 24 hours or sooner if the official CLI on `PATH` was updated. Run `./codex-orchestra --update` to check immediately or retry a failed build. The next launch uses the updated binary after the build succeeds. Build errors are recorded in `.orkestra/native/update.log` for background checks. If a release changes the TUI source layout, follow `AGENTS.md` to update the patch while the existing binary stays available.

Type `/orchestra` and press Enter inside Codex to open the role-model panel. From top to bottom, the eight roles are **Chief** (saved under the `chief` JSON key), **Reasoning**, **Execution**, **Debugging**, **Testing**, **Research**, **Image Generation**, and **Computer Use**, followed by **Kaydet** and **Kayıtlı model setleri**. The provider picker shows static role-aware model suggestions, and **Kayıtlı model setleri** lets you preview and activate saved benchmark sets or switch back to **Manuel**. Navigate with arrow keys, press Enter to select, and Esc to close. Rust panel sources live in `native/`. `./codex-orchestra` opens the Orchestra directory by default. Pass `-C DIR` to open another project.

### Persistent Role Models & Provider Scope

Choose a role, then pick a provider, model, and effort level. Model catalogs are read live from the installed `codex`, `agy`, and `opencode` CLIs:

| Provider | CLI | Supported Roles | Notes |
| --- | --- | --- | --- |
| **Codex CLI** (`codex`) | `codex exec` | All roles | Supports read-only and workspace-write tasks plus effort selection |
| **Antigravity CLI** (`agy`) | `agy -p` | All roles | Read-only tasks use isolated plan mode. Explicit write tasks use auto mode inside the workspace sandbox. |
| **OpenCode CLI** (`opencode`) | `opencode run --standalone` | `execution` only | Lists models from `opencode models` with no effort prompt. Write tasks use `--auto`; other tasks run under an agent that can only read. |

Selecting **Kaydet** (Save) persists your role assignments to Codex user settings and applies them to future sessions. They travel with every prompt out of sight: chat titles, resumed chats, and earlier prompts that you edit show only your own words. To clear a role, open it, choose **Atamayı kaldır**, and save. Any explicit model specified in a prompt overrides the saved role assignment.

**Chief** (`chief`) and **Computer Use** are optional roles supported on both **Codex** and **Antigravity** (including Gemini models).

Antigravity supports all eight roles. Execution tasks can use it for workspace edits when the plan explicitly sets `"write": true`. Those tasks run in Antigravity `auto` mode with the terminal sandbox enabled: workspace edits are allowed and safe commands run in the sandbox; operations outside that policy can still require approval. Tasks without `write: true` remain read-only, use plan mode, and receive only the files listed in `files`, staged in a temporary directory. They cannot run commands or read your home folder. A write task cannot also use `files`. Image generation through `orkestra run` needs a task with `"write": true`, because plan mode only describes the image.

- In a conversation, an assigned Chief supervises all agents as the senior engineer. Chief assigns tasks, defines dependencies and acceptance criteria, reviews every result and its evidence before dependent work or delivery, and sends results back for correction when needed. User instructions and permissions take precedence over Chief decisions.
- Computer Use requires access to an interactive UI tool. Work on the same screen runs sequentially, and the agent verifies the result in the interface.

### Auto-Pause on `/model`

On both Codex and Antigravity (`agy`), switching to a single model with `/model` after enabling Orchestra automatically pauses Orchestra so subsequent turns run purely on that selected model. Your saved roles stay, and chats that already received them are told to stop applying them:

- **In Codex:** `/model` pauses Orchestra. Open `/orchestra` and save again to resume. `/persistent` and `/goal` keep the current model and do not pause.
- **In Antigravity (`agy`):** `agy` uses an independent profile (`~/.orkestra/agy-orchestra.json`) that is off by default. Install the hook once; it checks your model choice before every model call and pauses the profile until you invoke `/orchestra` again. A single prompt on another model (`/model MODEL PROMPT`) counts as a choice too:

```sh
./orkestra hook install   # adds one entry to ~/.gemini/config/hooks.json and keeps your other hooks
./orkestra hook remove
```

### Role Benchmarks & Saved Model Sets

Use `./benchmark/orchestra-benchmark` (or `python3 -m benchmark`) to compare up to 3 candidate models per role (`chief`, `reasoning`, `execution`, `debugging`, and `testing`) across 3 synthetic read-only fixtures (requiring at least 2/3 correct answers to qualify) and save derived **Kalite**, **Token**, **Ekonomik**, and **Optimize** sets to `$ORKESTRA_HOME/benchmark-results.json` (default `~/.orkestra/benchmark-results.json`):

```sh
./benchmark/orchestra-benchmark run [--rates rates.json] candidates.json
./benchmark/orchestra-benchmark show [--json]
./benchmark/orchestra-benchmark optimize
./benchmark/orchestra-benchmark check-catalog
```

- `show` reads the saved benchmark record offline; `check-catalog` compares current provider catalogs against the saved fingerprint without invoking models or modifying saved sets.
- **Optimize** first filters by correctness. It selects each provider's finalist with equal weights for elapsed time and reported tokens. It uses elapsed time to compare finalists from different providers. Run `optimize` to add or refresh this set from the saved benchmark without calling any models.
- Inside Codex, `/orchestra` → **Kayıtlı model setleri** lets you preview a saved set merged over any unmeasured roles from your manual profile (`$CODEX_HOME/orchestra-role-models.json`). Selecting **Kaydet** writes the active snapshot to `$CODEX_HOME/orchestra-active-set.json` without overwriting the manual profile; choosing **Manuel** and saving removes the active overlay and restores your manual assignments.

### Full GPT and Gemini matrix

`./benchmark/orchestra-matrix plan` reads the Codex and Antigravity catalogs and prints the maximum call count. It runs zero model calls. The matrix includes the efforts advertised per GPT model and counts a Gemini variant with a fixed effort once. It covers the five roles listed above.

```sh
./benchmark/orchestra-matrix plan
# Example budget for a catalog with 70 model and effort combinations.
./benchmark/orchestra-matrix run --max-calls 1230 --json
# Resume the same checkpoint or publish its completed results to /orchestra.
./benchmark/orchestra-matrix run --max-calls 1230 --publish
```

Use the call limit printed by your own plan. A live run uses the CLI sessions and their provider quotas. The screen runs the three standard cases once per candidate. Up to three candidates per role advance to four runs of three separate finalist cases. Publishing requires at least 14 correct answers across the 15 trials for a candidate. The JSON report includes input, output and total tokens, median and p90 elapsed time, and provider errors. Missing measurements appear as `null`. Add `--rates rates.json` to report estimated USD costs where available.

The default checkpoint is `$ORKESTRA_HOME/benchmark-matrix-checkpoint.json` (default `~/.orkestra`). Rerun with the same catalogs, rates, timeout and checkpoint to resume. An interrupted call is counted in the budget and recorded as interrupted. When a provider reports a spent quota, the run stops without recording that call; run the same command again after the limit resets. The per-call timeout defaults to 180 seconds and can be set with `--timeout-seconds`. Use `--checkpoint PATH` with a new path to collect a fresh set of samples. Only `--publish` writes the qualified sets to `benchmark-results.json`. The panel can then preview and activate those sets.

## Bidirectional Orchestra from Antigravity (`agy`)

Antigravity sessions keep an independent Orchestra profile separate from Codex. Typing `/orchestra` in Antigravity (`agy`) displays the live 8-role assignments Markdown table and status directly in chat so roles can be viewed and updated conversationally without Codex's TUI panel. To enable Orchestra and cross-provider delegation from both Codex and Antigravity (Antigravity delegation from Codex, Codex delegation from Antigravity, and OpenCode delegation from both), symlink the bundled skills into `~/.agents/skills`:

```sh
mkdir -p "$HOME/.agents/skills"
for skill in orchestra antigravity-delegation codex-delegation opencode-delegation; do
  target="$HOME/.agents/skills/$skill"
  if [[ ! -e "$target" && ! -L "$target" ]]; then
    ln -s "$(pwd -P)/.agents/skills/$skill" "$target"
  fi
done
```

Manage Antigravity's independent role profile from the terminal with `orkestra roles`:

```sh
./orkestra roles show
./orkestra roles set execution opencode opencode/big-pickle
./orkestra roles set execution codex gpt-5.4 --effort high
./orkestra roles set reasoning antigravity gemini-4-neon-high
./orkestra roles pause --reason model
./orkestra roles resume
./orkestra roles clear
```

## Using Orchestra in Codex

All four bundled skills live under `.agents/skills/`:

- `orchestra` (`.agents/skills/orchestra/SKILL.md`) applies provider, model, and effort assignments across roles.
- `antigravity-delegation` (`.agents/skills/antigravity-delegation/SKILL.md`) delegates scoped Antigravity tasks through `.agents/skills/antigravity-delegation/scripts/delegate.sh`; `--write` enables explicitly authorized workspace edits, while the default remains isolated and read-only.
- `codex-delegation` (`.agents/skills/codex-delegation/SKILL.md`) delegates scoped work to Codex from Antigravity.
- `opencode-delegation` (`.agents/skills/opencode-delegation/SKILL.md`) delegates implementation work to OpenCode.

In Codex, select `orchestra` from `/skills` or write `$orchestra ...` to apply task-specific overrides. Use `/orchestra` to save persistent role models. The delegation skills can also be invoked directly: `$antigravity-delegation ...` runs the standalone `scripts/delegate.sh` runner. By default it stages only explicitly listed workspace-relative `--file` inputs in an isolated temporary working directory. For an explicitly authorized edit, pass `--write`; do not combine it with `--file`. Follow up on a task with `--conversation <conversation_id>` to resume the same Antigravity session.

## Using `/orchestra` in Any Project

After building `./codex-orchestra --update` and symlinking the skills above, install a global symlink so you can launch `codex-orchestra` from any project directory:

```zsh
mkdir -p "$HOME/.local/bin"
orchestra_command="$HOME/.local/bin/codex-orchestra"
if [[ ! -e "$orchestra_command" && ! -L "$orchestra_command" ]]; then
  ln -s "$(pwd -P)/codex-orchestra" "$orchestra_command"
else
  printf '%s\n' "Target already exists: $orchestra_command"
fi
```

Ensure `~/.local/bin` is on your `PATH` (add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` if needed). To invoke the Orchestra-enabled build with the plain `codex` command in interactive shells, add this function to `~/.zshrc`:

```zsh
codex() {
  "$HOME/.local/bin/codex-orchestra" "$@"
}
```

Reload with `source ~/.zshrc`, then run `codex` or `codex-orchestra` inside any repository and type `/orchestra`. Subprocesses spawned by Orchestra continue to use the `codex` executable resolved from `PATH`.

## Task Plan Reference

`workspace` is resolved relative to the plan file. Each entry in `tasks` contains `id`, `provider`, `model`, and `prompt`:

- `provider`: `codex`, `antigravity`, or `opencode`.
- `depends_on`: list of task IDs that must finish first. Dependency outputs are injected as context into downstream prompts, even across different providers.
- `effort`: optional reasoning effort supported by the selected provider and model (not supported for `opencode`; optional for Antigravity models whose display name already pins an effort).
- `write`: set `true` for tasks that edit workspace files (supported by all providers; write tasks run exclusively without concurrent siblings). Antigravity writes run in `auto` mode with `--sandbox` from the workspace. Its user and sandbox permission rules still apply.
- `files`: Antigravity-only list of workspace-relative files copied into an isolated temporary directory for read-only review. Do not use it with `write: true`.
- `role`: optional task role tag (`reasoning`, `execution`, `debugging`, `testing`, `research`, `image_generation`, `computer_use`). Tasks using `opencode` with a `role` must use `execution`. The supervisor is configured separately in the plan's top-level `chief` field.

A `computer_use` task can use Codex or Antigravity: Codex requires a successful call to the `cua_repl` MCP `js` tool and a verified `UI_OK` result, while Antigravity requires a `UI_OK` result verified in an interactive UI tool.

Independent read-only tasks run up to 2 at a time by default; override concurrency with `-j N`. Tasks with `write: true` run exclusively.

## Tests

```sh
python3 -m tests.run                     # all Python tests
python3 -m tests.run security launcher   # only files whose name contains a word
./codex-orchestra --test                 # Rust tests of the /orchestra panel
```

The Python tests need no packages and use fake providers. They run with a temporary home folder, and a guard fails every test that reaches your settings, a real CLI, another running program, or the internet. `python3 -m tests.run --coverage` also measures line coverage after `pip install -r requirements-dev.txt`. The Rust tests build the patched Codex sources in `.orkestra/native`, which takes a while and needs about 20 GB of free disk space until the next `--build` removes them.

## License

This project is open source and licensed under the [MIT License](LICENSE).
