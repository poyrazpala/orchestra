# Orchestra Guide

Orchestra lets one Chief model lead agents on Codex, Antigravity, Claude Code, and OpenCode. Python without packages, and a Rust panel that is patched into Codex. Details are in `README.md`: list its headings first (`grep -n '^#' README.md`) and read only the section you need.

## Read Little

- Choose the file from the table, find the place with `grep -n`, and read only that range. Do not print several whole files with one command.
- Do not read as a whole: `README.md` (50 KB), `core/providers.py`, `orchestra`, `tests/test_orchestra.py`, and the benchmark's case files (about 1,000 lines each). Leave `.orchestra/` out of searches: it holds other checkouts, builds, and run logs.
- Read the place that you change and its callers. Do not assume.

## Where Things Are

| Work | File |
| --- | --- |
| Commands, checks of roles, task plans | `orchestra` |
| Sessions of the roles, openings, the Chief's loop | `core/agents.py` |
| Starting each provider, sandboxes, listening | `core/providers.py` |
| Fallback and partner models | `core/fallback.py` |
| `orchestra watch`, `usage`, `doctor` | `core/live.py`, `core/usage.py`, `core/doctor.py` |
| Differences of Windows, locks, processes | `core/system.py` |
| Building and starting the Codex panel | `core/panel.py`, its Rust source in `native/` |
| Rules that the Chief gets | `native/orchestra_chief_rules.md`, `native/orchestra_media_rules.md` |
| Hooks of Antigravity and Claude Code | `hooks/agy_hook.py`, `hooks/claude_hook.py` |
| The `/orchestra` skill | `.agents/skills/orchestra/SKILL.md` |
| Benchmarks | `benchmark/`, the third version in `benchmark/v3/` |

## Tests and Rules

- Run the related tests first, then all: `python3 -m tests.run agents providers`, `python3 -m tests.run`. Inside a sandbox some fail because they need local ports and processes. `./orchestra test` builds the panel and takes long; only a change in `native/` needs it.
- Every test file begins with `import tests`, which keeps it away from your settings, real tools, and the internet.
- A change of a command, a role, or a rule also changes `README.md` and the skill. Messages to the user are Turkish, documents and code are English.
- No loose Python files in the root. macOS, Linux, and Windows have to work.
- If `.orchestra/installed` exists, it is the Git checkout that the tools of this computer run from, and it is live. Edit the top level, test, then copy the changed files there. It may hold uncommitted work of another chat: add files by name.

## Codex Release Updates

- When the user wants to update Codex, verify the official stable CLI version via `@openai/codex@latest` on npm and update Orchestra to the same release with `./orchestra update`.
- Preserve Orchestra's `/orchestra` panel, saved role assignments, and the terminal `codex` command setup. If the official release changed the TUI source layout, adapt the local patch, run the tests, and retry the update.
- Verify the built version before installing. After a successful install, check `codex --version` and the `/orchestra` panel in an interactive zsh shell. On build or compatibility errors, keep the existing installation intact and report the blocker.
