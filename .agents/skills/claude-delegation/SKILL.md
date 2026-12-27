---
name: claude-delegation
description: Use when running in Codex or Antigravity (agy) and the user asks to consult Claude or delegate a single scoped analysis, debugging, testing, research, or implementation task to a specific Claude model through claude -p. Not for the roles of an active Orchestra, which `orchestra agent` reaches.
---

# Delegate tasks to Claude

Use the official Claude Code CLI (`claude -p`) as a scoped subagent from Codex or Antigravity. An explicit Claude request or invocation of this skill authorizes the stated delegation within the supplied scope. For a role of an active Orchestra run `orchestra agent ROLE 'message'` instead: it keeps one session per role. Keep account credentials in Claude Code's native sign-in flow.

1. Define the scoped task, workspace path, access mode (read-only for analysis, review, or diagnosis; writing only when file edits or test runs are explicitly authorized), and expected output format. Exclude secrets and unrelated data.
2. Locate `claude` on `PATH`. When a specific model is requested, pass `--model` with an alias (`opus`, `sonnet`, `haiku`, `fable`), which stands for its newest version, or a full model ID. When a reasoning effort is requested, pass `--effort` with `low`, `medium`, `high`, `xhigh`, or `max`. If the user leaves the model open, omit `--model`. To inspect available models, use the Orchestra checkout's `orchestra models claude`.
3. Run `claude -p` in the workspace with `--restricted --strict-mcp-config --permission-prompts none --output-format json`, which leaves out the user's hooks, plugins, and servers and never waits for an approval. Pass the prompt via stdin and set a timeout suited to the task. The caller's own sandbox must allow network access.
   - Read-only: `--tools Read,Grep,Glob --permission-mode dontAsk`. Claude can only read files inside the workspace. For research add `WebSearch,WebFetch` to `--tools` and allow them with `--allowedTools`.
   - Writing: `--tools Read,Grep,Glob,Edit,Write,Bash --allowedTools Bash --permission-mode acceptEdits` together with the sandbox settings of the example. Its commands can then change only the workspace and reach no network. On Windows this sandbox needs WSL2, so delegate only read-only tasks there. Do not use `--dangerously-skip-permissions`.
4. Check the exit code and the JSON object on stdout: `is_error` must be false, and `result` holds the answer. Verify material claims or edits against the workspace, then summarize and attribute Claude's findings or changes. `usage` holds the token counts.
5. Send every follow-up on the same task to the same session with `--resume` and the `session_id` from the JSON object, from the same folder and with the same options. A new call knows nothing of the earlier one.
6. On failure, read `result`, `errors`, and stderr to distinguish sign-in, model availability, quota, and timeout errors. Report any remaining blocker rather than silently falling back to a different model or provider.

## Example

Read-only review or diagnosis, and a follow-up in the same session:

```sh
ask() {
  claude -p --restricted --strict-mcp-config --permission-prompts none --output-format json \
    --model "$claude_model" --effort "$effort" \
    --tools Read,Grep,Glob --permission-mode dontAsk "$@"
}
ask <<'EOF'
Review src/app.py for correctness regressions. Return findings with file and line references. Read only.
EOF
ask --resume "$session_id" <<'EOF'
I fixed the first finding. Check it again.
EOF
```

In PowerShell the prompt goes in through a pipe:

```powershell
@'
Review src/app.py for correctness regressions. Return findings with file and line references. Read only.
'@ | claude -p --restricted --strict-mcp-config --permission-prompts none --output-format json --model $claude_model --tools "Read,Grep,Glob" --permission-mode dontAsk
```

Workspace-write implementation or verification (only when authorized for the task, not on Windows without WSL2):

```sh
claude -p --restricted --strict-mcp-config --permission-prompts none --output-format json \
  --model "$claude_model" \
  --tools Read,Grep,Glob,Edit,Write,Bash --allowedTools Bash --permission-mode acceptEdits \
  --settings '{"sandbox": {"enabled": true, "failIfUnavailable": true, "autoAllowBashIfSandboxed": true, "allowUnsandboxedCommands": false}}' <<'EOF'
Implement the requested fix in src/app.py and run the unit tests. Report changed files and test results.
EOF
```
