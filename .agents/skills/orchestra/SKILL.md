---
name: orchestra
description: Use when the user explicitly selects Orchestra to assign providers, models, or reasoning effort to tasks, or when the terminal supplies saved Orkestra role assignments.
---

# Orchestra

Apply model assignments to tasks in the current conversation bidirectionally across **Codex**, **Antigravity (`agy`)**, and **OpenCode (`opencode`)** (with OpenCode dedicated to `execution`). Keep the original request and its scope. For a standalone assignment request, report the assignments and stop. For saved assignments attached to a work request, pass them to the session's delegation tools when that work calls for delegation. This skill never creates or previews a plan or launches the Orkestra plan runner.

| Role | Work |
| --- | --- |
| `chief` | Optional supervisor for all agents (Codex or Antigravity) |
| `reasoning` | Analysis, ideation, and evaluating options |
| `execution` | Implementation, editing, and other hands-on work |
| `debugging` | Diagnosing bugs and failures |
| `testing` | Running tests and verifying behavior |
| `research` | Finding, checking, and synthesizing sources |
| `image_generation` | Creating or editing images with an image-generation tool |
| `computer_use` | Optional role for work in an interactive interface (Codex or Antigravity) |

## Chief Supervision

When assigned, Chief acts as the senior engineer supervising all participating agents. Have Chief assign tasks, determine dependencies, and set acceptance criteria before agents begin. Give Chief each result and its evidence to review before dependent tasks start or the result is delivered. If Chief requests corrections, return the work to the responsible agent and have Chief review the revised result. User instructions and permissions take precedence over Chief decisions.

## Computer Use

Use `computer_use` only when the selected provider session (Codex or Antigravity) has an interactive UI tool. Sequence all work on the same screen and verify the outcome in the interface before reporting completion. Codex CLI plans require a successful call to the `cua_repl` MCP `js` tool and a verified result; Antigravity CLI plans require a verified `UI_OK` result from an interactive UI tool.

## Independent Profiles & Host Routing

Codex and Antigravity keep **independent** Orchestra profiles so normal sessions on either CLI are never coupled to the other:

- **When running in Codex:** Use the saved Codex role assignments supplied by the terminal (`/orchestra` panel). Keep `codex` roles on Codex; delegate `antigravity` roles through `antigravity-delegation` (`agy -p`), including execution edits when the task explicitly grants workspace write access; delegate `opencode` (`execution`) through `opencode-delegation` (`opencode run`). If the terminal indicates low Codex quota, prefer Antigravity only for compatible unassigned review tasks.
- **When running in Antigravity (`agy`):** Orchestra is **off by default** and independent from Codex's profile. Manage Antigravity's own profile via the checkout's `orkestra roles` CLI (`show`, `set`, `unset`, `pause`, `resume`, `clear`) resolved from this skill's real path:
  - Keep `antigravity` roles on Antigravity (direct execution, `invoke_subagent`, or `image-generator` for `image_generation`). For edits, preserve explicit `write` authorization and workspace/sandbox limits.
  - Delegate `codex` roles through `codex-delegation` (`codex exec`, using `--sandbox read-only` for analysis/review and `--sandbox workspace-write` only when edits or write-capable tests are part of the task).
  - Delegate `opencode` (`execution`) through `opencode-delegation` (`opencode run --standalone --auto --format json --archived`). OpenCode is restricted to `execution` and does not accept `--effort`.

## Auto-Disable on `/model` (Both Sides)

If the user switches models with `/model` after setting up Orchestra, **Orchestra becomes disabled/paused until the user invokes `/orchestra` again**, so the user can run the entire task on that single selected model:

- **In Codex:** Selecting a model via `/model` automatically pauses Codex's Orchestra until `/orchestra` is opened and saved again.
- **In Antigravity (`agy`):** The hook that `orkestra hook install` registers pauses the saved profile and adds an `[ORKESTRA_PAUSED]` system message to the chat. If a `<USER_SETTINGS_CHANGE>` notification reports a `Model Selection` change after `/orchestra` was activated in the conversation and no such message follows, run `orkestra roles pause --reason model` yourself. In both cases immediately stop applying Orchestra role assignments and cross-provider delegation, and handle all subsequent turns directly with the selected model until the user explicitly invokes `/orchestra` again.

## Rules & Interaction

Use only the roles relevant to the request. A task-specific selection overrides its saved role selection. Honor the specified provider, exact model, and effort. For unassigned roles, follow the current session's model conventions.

Check that the selected provider has the tools the task requires. Research that needs external sources requires source access, and image generation requires an image-generation tool. If the selected provider, model, effort, or tool is unavailable, report the limitation and keep the recorded assignment.

When the user explicitly asks to change model assignments in an existing file, edit only the requested assignments. When the user asks to see available models, resolve this skill's real path and use the checkout's `orkestra models codex`, `orkestra models antigravity`, or `orkestra models opencode`.

When `/orchestra` opens in Antigravity (`agy`):

Antigravity does not use Codex's native TUI panel, so `/orchestra` is managed directly in chat using a live Markdown table of Antigravity's independent profile (`~/.orkestra/agy-orchestra.json`), resolved through the checkout's `orkestra roles` CLI.

- **Without a work request or new assignments (bare `/orchestra`):** Always run `orkestra roles show` (or `orkestra roles show --json`) and **immediately display the live 8-role Markdown table** (numbered 1–8: `chief`, `reasoning`, `execution`, `debugging`, `testing`, `research`, `image_generation`, `computer_use`, showing status, provider, model, effort, and `Atanmadı` for unassigned roles) directly in chat. Then concisely offer next actions in chat:
  - If saved roles exist and are paused, ask whether to resume (`orkestra roles resume`), update, or clear them.
  - Otherwise invite the user to assign, change, or clear any role directly in chat (or ask to list available models via `orkestra models codex`, `orkestra models antigravity`, or `orkestra models opencode`).
- **With new role assignments or profile actions** (setting, unsetting, pausing, resuming, or clearing roles): apply them via `orkestra roles set/unset/pause/resume/clear ...`, display the updated 8-role Markdown table and status directly in chat, and stop unless a work request is also included.
- If sandbox restrictions block reading or writing `~/.orkestra/agy-orchestra.json` (`Operation not permitted`), re-run that single `orkestra roles ...` command outside the sandbox so the user's live profile is shown or updated accurately.
