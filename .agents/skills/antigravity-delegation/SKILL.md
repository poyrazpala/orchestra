---
name: antigravity-delegation
description: Use when running in Codex and the user asks to consult Google Antigravity, get a second opinion or code review, or delegate a single scoped task including explicitly authorized workspace edits to a particular Antigravity model through agy. Not for the roles of an active Orchestra, which `orchestra agent` reaches.
---

# Delegate tasks to Antigravity

Use the official Antigravity CLI as a subagent for a specific task. An explicit Antigravity request or invocation of this skill authorizes the stated delegation within the supplied scope. For a role of an active Orchestra run `orchestra agent ROLE 'message'` instead: it keeps one session per role. A generic second-opinion request does not authorize sending context to Antigravity. Use the unmodified CLI through its supported agent interface and keep account credentials in the native sign-in flow. [Google's supported use](https://antigravity.google/docs/faq#can-i-use-antigravity-cli-headless-mode-from-another-harness-or-share-accounts)

1. Define the task, authorized workspace, and expected result. Set `delegate_script` to the absolute path of `scripts/delegate.py` next to this `SKILL.md` and invoke it from the workspace root. The default is read-only: pass only authorized workspace-relative `--file` inputs; the runner stages them in a temporary directory outside the home folder, uses plan mode, and denies commands and reads in the home folder. Put everything the task needs into the prompt and `--file` inputs. For an explicitly authorized workspace edit task, pass `--write` and do not pass `--file`; this runs in the workspace with `--mode auto --sandbox`, so Antigravity can edit workspace files and run commands permitted by its sandbox and user settings. Do not use `--dangerously-skip-permissions` or grant access outside the authorized workspace. Exclude credentials, secrets, and unrelated repository data. The runner requires Python 3.10+; on Windows start it with `python` instead of `python3`. The task description must state the requested edits and their scope.
2. The runner looks for `agy` on PATH and then at `~/.local/bin/agy`. Use `python3 "$delegate_script" models` to inspect available model slugs. When the user asks for a particular model, pass its exact slug using `--model`. The CLI rejects unavailable models. When the user leaves the choice open, use the CLI default.
3. Run `python3 "$delegate_script" run` with a timeout, optional conversation ID, optional effort, explicit `--file` inputs for read-only tasks or `--write` for authorized edits, and a prompt after `--`. The runner applies `--mode plan --sandbox` for read-only tasks, or `--mode auto --sandbox` for writes. Pass the prompt as a literal argument. Keep the session's permissions in force. [Headless mode](https://antigravity.google/docs/cli/headless/)
4. The runner succeeds only when the CLI exits successfully and emits one valid JSON object with `status` equal to `SUCCESS` and a nonblank `response` string. It preserves that JSON on stdout and surfaces CLI stderr or a JSON error on failure. Verify material claims against the available evidence, and attribute Antigravity's findings. Use `usage` for run token counts when requested. Google-account runs use the signed-in account's Antigravity quota, which `agy usage` reports. [Antigravity plans](https://antigravity.google/docs/plans)
5. For a scoped follow-up, resume with `--conversation` and the exact `conversation_id` from that task. Keep the same model selector when the user specified one. On failure, use stderr and the JSON `error` to distinguish sign-in, network, model, quota, and timeout issues. Report any blocker that remains within the session's permissions. For sign-in, direct the user to the interactive `agy` login flow.

## Example

Set `delegate_script` to this skill's `scripts/delegate.py` path. Run from the workspace root containing the authorized `review.patch`. Populate `antigravity_model_slug` with the exact model slug from `python3 "$delegate_script" models`. Omit `--model` when the user leaves the choice open.

```sh
python3 "$delegate_script" run --model "$antigravity_model_slug" \
  --timeout 2m --file review.patch -- \
  'Review only review.patch for correctness regressions. Return findings with file and line references. Read only.'
```
