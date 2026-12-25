---
name: opencode-delegation
description: Use when running in Codex or Antigravity (agy) and the user asks to delegate a single implementation or editing task to a specific OpenCode model through opencode run. Not for the execution role of an active Orchestra, which `orchestra agent` reaches.
---

# Delegate execution tasks to OpenCode

Use the official OpenCode CLI (`opencode run`) as a scoped execution subagent from either **Codex** or **Antigravity (`agy`)**. An explicit OpenCode request or invocation of this skill authorizes the stated delegation within the supplied scope. For the `execution` role of an active Orchestra run `orchestra agent execution 'message' --write` instead: it keeps one session per role. Keep provider credentials in OpenCode's native configuration.

1. Define the scoped implementation task (`execution`), target workspace path, files to modify, and expected verification or output summary. Exclude unrelated secrets and data.
2. Locate `opencode` on `PATH` (or check `/opt/homebrew/bin/opencode`, `~/.opencode/bin/opencode`, `~/.local/bin/opencode`). Inspect available models with the Orchestra checkout's `orchestra models opencode` (or `opencode models`). In Orchestra, OpenCode is dedicated to `execution` and its models do not accept a reasoning effort parameter.
3. Run `opencode run` non-interactively in the target workspace with `--standalone` (otherwise a shared background server does the work and continues after a timeout), `--model "<opencode_model_id>"`, `--format json`, `--archived` (so scripted runs stay out of interactive session lists), and `--auto`. OpenCode has no read-only mode, and leaving `--auto` out does not keep it from editing files, so delegate only tasks that may change the workspace. Pass the prompt after `--` and set a timeout suited to the task.
4. Parse the NDJSON `stdout`: concatenate `part.text` from `"type": "text"` events, and inspect `"type": "error"` events alongside the exit code. Verify the resulting file changes in the workspace (such as diff and tests) and summarize/attribute OpenCode's changes.
5. On failure (such as free-tier rate limits / `provider.free-limit`, authentication, model availability, or timeouts), report the exact error clearly rather than silently falling back to another model or provider.

## Example

Workspace execution / implementation task:

```sh
opencode run \
  --standalone \
  --model "$opencode_model_id" \
  --format json \
  --archived \
  --auto \
  -- "Implement the requested fix in src/app.py and report changed files and verification results."
```
