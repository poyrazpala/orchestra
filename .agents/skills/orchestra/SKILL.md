---
name: orchestra
description: Use when the user explicitly selects Orchestra to assign providers, models, or reasoning effort to tasks, or when the terminal supplies saved Orchestra role assignments.
---

# Orchestra

Work with the models that the user has assigned to roles across **Codex**, **Antigravity (`agy`)**, **Claude Code (`claude`)**, and **OpenCode (`opencode`)**. The Chief is the model the user talks to; the other nine roles are its subagents. Keep the original request and its scope. For a standalone assignment request, report the assignments and stop. This skill never creates or previews a plan or launches the Orchestra plan runner.

| Role | Work |
| --- | --- |
| `chief` | Talks to the user, leads the work, and directs the other roles (Codex, Antigravity, or Claude) |
| `reasoning` | Analysis, ideation, and evaluating options |
| `execution` | Implementation, editing, and other hands-on work |
| `debugging` | Diagnosing bugs and failures |
| `testing` | Running tests and verifying behavior |
| `research` | Finding, checking, and synthesizing sources |
| `image_generation` | Creating or editing images with an image-generation tool |
| `computer_use` | Optional role for work in an interactive interface (Codex or Antigravity) |
| `sound_engineer` | Listens to sound that another role has made and reports findings with their times (a Gemini model on Antigravity, or a Codex model that can hear) |
| `video_engineer` | Watches video that another role has made and reports findings with their times (a Gemini model on Antigravity) |

## Chief and Subagents

While Orchestra is active, the terminal tells the chat who its Chief is, which agents it has, and which command reaches them. In Codex these instructions stand in front of the user's message, in Antigravity they arrive as an `[ORCHESTRA_CHIEF]` system message, and in Claude Code a hook adds them next to the message. Follow them. They cover three cases:

- **This chat is the Chief** (the Chief's model runs here, or no Chief is assigned). Lead like a senior engineer: answer the user, do small work yourself, give larger work to the matching role, judge each result by its evidence, and send corrections to the same agent. User instructions and permissions take precedence.
- **The Chief runs in its own session** (its model belongs to another tool, or the Antigravity or Claude Code chat runs another model). This chat is only a go-between: run `orchestra chief` for every user message and show the answer unchanged. The Chief directs the agents itself.
- **No instructions arrived** (Orchestra is paused or off). Work with the chat's own model.

Every role keeps one session per chat, so a follow-up costs no new start:

- `orchestra agent ROLE 'message'` opens the role's session with the first message and continues it with every later one. Add `--write` when the work changes files, runs commands or tests, or creates an image, and `--new` only for work that has nothing to do with the agent's earlier work. Every round, correction, and final check of the same work goes to the open session, however large it has grown. A message that would end an open session, with `--new` or from another folder, comes back once with a reminder of what the session is about.
- In Codex, roles on `codex` are the chat's own subagents: start each one once with `spawn_agent`, using the listed model and effort, then continue it with `followup_task`.
- `orchestra chief` takes the user's stored messages to the Chief. Add `--write` when the request needs changes or commands, and `--note 'text'` for what the Chief cannot see, such as a picture or earlier work in this chat.

Run both commands outside the sandbox, since they need the network and the provider's sign-in. They can take minutes: wait for the end and do not send the same message twice. In Claude Code, start them with `run_in_background` and read the output file when the notification arrives. When a chat was started from inside another tool's chat, name your own with `--host codex`, `--host antigravity`, or `--host claude`. Do not use the delegation skills, `codex exec`, `agy -p`, `claude -p`, `opencode run`, or Claude Code's Agent tool for assigned roles, because each of those calls starts a new session.

After a `--write` message the answer ends with an `[orchestra]` line that names the files Git saw changing. It is measured, not written by the agent: when it contradicts the agent's report, trust the line and ask the agent about it.

A role may have a fallback model that the user has chosen, for when the quota of its own is spent: `orchestra roles set ROLE PROVIDER MODEL --fallback --host TOOL` and `orchestra roles unset ROLE --fallback --host TOOL`, where TOOL may also be `codex`. Never assign one on your own. When a command answers that the other model does not know the earlier messages, send the whole task again with everything that model needs. An answer that ends with `[orchestra] Bu işi yedek yaptı` came from the fallback.

A role may also have a partner model that the user has chosen: `orchestra roles set ROLE PROVIDER MODEL --partner --host TOOL` and `orchestra roles unset ROLE --partner --host TOOL`. Never assign one on your own. A message without `--write` gets both answers, each under an `[orchestra]` line that names its model: combine what they agree on and settle the differences from the evidence. A `--write` message goes to the model of the role only.

When the user asks what the roles have used or how much quota is left, or writes `/orchestra usage`, run `orchestra usage` and show its output. When something in Orchestra does not work, or the user writes `/orchestra doctor`, run `orchestra doctor` first and show what it found. When the user asks what the agents are doing, or writes `/orchestra watch`, run `orchestra watch --once` and show its output. None of these calls a model or changes an assignment.

## Computer Use

Use `computer_use` only when the selected provider session (Codex or Antigravity) has an interactive UI tool. Sequence all work on the same screen and verify the outcome in the interface before reporting completion. Codex CLI plans require a successful call to the `cua_repl` MCP `js` tool and a verified result; Antigravity CLI plans require a verified `UI_OK` result from an interactive UI tool.

## Sound and Video

`sound_engineer` and `video_engineer` produce nothing. Most models cannot listen to audio, so after a role has made sound or video, send the file's path, how it should be, and whether the video has sound, without `--write`. Give each finding with its time to the role that makes the file, then have the same session check the new version. A finding is an impression and its small details can be wrong, so have the producing role measure what can be measured, such as a count of clicks, a level, or a duration, before it changes anything. Video needs a Gemini model on Antigravity. Sound needs such a model or a Codex model that can hear, today only `gpt-6.3-astra`. Gemini sends the file to Google, Codex sends it to OpenAI. A Codex listener takes `wav`, `mp3`, `m4a`, `webm`, and `ogg` files of up to 39 MB; write the path in the message. To let it listen beside Gemini: `orchestra roles set sound_engineer codex gpt-6.3-astra --partner --host TOOL`.

## Independent Profiles

Codex, Antigravity, and Claude Code keep **independent** Orchestra profiles, so normal sessions on one tool are never coupled to another:

- **In Codex:** the `/orchestra` panel saves the roles. Kaydet hands the open chat over to the Chief, and new chats start with the Chief's model.
- **In Antigravity (`agy`):** Orchestra is **off by default**. Manage its profile with the checkout's `orchestra roles` CLI (`show`, `set`, `unset`, `pause`, `resume`, `clear`), resolved from this skill's real path. The hook that `orchestra hook install` registers puts the Chief in charge from the next message on. The chat itself is the Chief only while it runs the Chief's model, which the user selects with `/model` before activating the roles.
- **In Claude Code:** Orchestra is **off by default** too. Its profile is `~/.orchestra/claude-orchestra.json`. Use the same `orchestra roles` commands with `--host claude`; `orchestra hook install --host claude` registers the hook. As in Antigravity, the chat is the Chief only while it runs the Chief's model or no Chief is assigned.

OpenCode is restricted to `execution` and does not accept an effort. Claude takes every role except `image_generation`, `computer_use`, `sound_engineer`, and `video_engineer`. Codex takes every role except `video_engineer`, and `sound_engineer` only with a model that can hear. On Antigravity, `sound_engineer` and `video_engineer` take only Gemini models.

## Auto-Disable on `/model` (Every Tool)

If the user switches models with `/model` after setting up Orchestra, **Orchestra becomes disabled/paused until the user invokes `/orchestra` again**, so the user can run the entire task on that single selected model:

- **In Codex:** Selecting a model via `/model` automatically pauses Codex's Orchestra until `/orchestra` is opened and saved again.
- **In Antigravity (`agy`):** The hook that `orchestra hook install` registers pauses the saved profile and adds an `[ORCHESTRA_PAUSED]` system message to the chat. If a `<USER_SETTINGS_CHANGE>` notification reports a `Model Selection` change after `/orchestra` was activated in the conversation and no such message follows, run `orchestra roles pause --reason model` yourself. In every case immediately stop applying Orchestra role assignments and giving work to the agents, and handle all subsequent turns directly with the selected model until the user explicitly invokes `/orchestra` again.
- **In Claude Code:** The hook that `orchestra hook install --host claude` registers pauses the saved profile, tells the user, and adds a text to every chat that had the roles. If the user reports that nothing was paused, run `orchestra roles pause --host claude --reason model` yourself.

## Rules & Interaction

Use only the roles relevant to the request. A task-specific selection overrides its saved role selection. Honor the specified provider, exact model, and effort. The Chief does the work of unassigned roles itself.

Check that the selected provider has the tools the task requires. Research that needs external sources requires source access, and image generation requires an image-generation tool. If the selected provider, model, effort, or tool is unavailable, report the limitation and keep the recorded assignment. Only a fallback that the user has assigned may stand in, and Orchestra switches to it by itself.

When the user explicitly asks to change model assignments in an existing file, edit only the requested assignments. When the user asks to see available models, resolve this skill's real path and use the checkout's `orchestra models codex`, `orchestra models antigravity`, `orchestra models opencode`, or `orchestra models claude`.

When `/orchestra` opens in Antigravity (`agy`) or Claude Code:

These tools do not have Codex's native TUI panel, so `/orchestra` is managed directly in chat using a live Markdown table of the tool's own profile, resolved through the checkout's `orchestra roles` CLI. In Claude Code add `--host claude` to every `orchestra roles` command below, in Antigravity `--host antigravity`.

- **Without a work request or new assignments (bare `/orchestra`):** Always run `orchestra roles show` (or `orchestra roles show --json`) and **immediately display the live 10-role Markdown table** (numbered 1–10: `chief`, `reasoning`, `execution`, `debugging`, `testing`, `research`, `image_generation`, `computer_use`, `sound_engineer`, `video_engineer`, showing status, provider, model, effort, and `Atanmadı` for unassigned roles) directly in chat. Beside a Claude alias keep the version that the command names, such as `opus` (Opus 5.6). Then concisely offer next actions in chat:
  - The hook opens a paused Orchestra as soon as the user sends `orchestra` or `/orchestra` alone. If saved roles are still paused, run `orchestra roles resume` without asking and show the new table.
  - Otherwise invite the user to assign, change, or clear any role directly in chat (or ask to list available models via `orchestra models codex`, `orchestra models antigravity`, `orchestra models opencode`, or `orchestra models claude`).
- **With new role assignments or profile actions** (setting, unsetting, pausing, resuming, or clearing roles): apply them via `orchestra roles set/unset/pause/resume/clear ...`, display the updated 10-role Markdown table and status directly in chat, and stop unless a work request is also included.
- If the command notes that the hook is missing, offer to run `orchestra hook install` for this tool, because the roles have no effect in the chat without it.
- If sandbox restrictions block reading or writing the profile in `~/.orchestra` (`Operation not permitted`), re-run that single `orchestra roles ...` command outside the sandbox so the user's live profile is shown or updated accurately.
