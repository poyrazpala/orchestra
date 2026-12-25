---
name: codex-delegation
description: Use when running in Antigravity (agy) and the user asks to consult Codex or delegate a single scoped analysis, debugging, testing, or implementation task to a specific Codex model through codex exec. Not for the roles of an active Orchestra, which `orchestra agent` reaches.
---

# Delegate tasks to Codex

Use the official Codex CLI (`codex exec`) as a scoped subagent from Antigravity. An explicit Codex request or invocation of this skill authorizes the stated delegation within the supplied scope. For a role of an active Orchestra run `orchestra agent ROLE 'message'` instead: it keeps one session per role. Keep account credentials in Codex's native sign-in flow.

1. Define the scoped task, workspace path, access mode (`read-only` for analysis, review, or diagnosis; `workspace-write` only when file edits or write-capable test runs are explicitly authorized), and expected output format. Exclude secrets and unrelated data.
2. Locate `codex` on `PATH`. When a specific model is requested, pass `--model "<codex_model_slug>"`. When a reasoning effort is requested, pass `-c 'model_reasoning_effort="<effort>"'`. If the user leaves the model open, omit `--model` to use Codex's default. To inspect available models, use the Orchestra checkout's `orchestra models codex`.
3. Run `codex exec` non-interactively with `-c 'approval_policy="never"' --skip-git-repo-check --disable multi_agent --disable multi_agent_v2`, the chosen `--sandbox` (`read-only` or `workspace-write`), and `--output-last-message <temp_file>`. Create a new file with `mktemp` for every run, so that parallel tasks cannot overwrite each other's answer. Pass the prompt via stdin (`-`) and set a timeout suited to the task.
4. Check the process exit code and read `<temp_file>`. Verify material claims or edits against the workspace, summarize and attribute Codex's findings or changes, and clean up the temporary output file.
5. On failure, inspect stderr to distinguish authentication, model availability, quota, sandbox, or timeout errors. Report any remaining blocker rather than silently falling back to a different model or provider.

## Example

Read-only review or diagnosis:

```sh
response=$(mktemp)
codex exec \
  -c 'approval_policy="never"' \
  --skip-git-repo-check \
  --disable multi_agent \
  --disable multi_agent_v2 \
  --model "$codex_model_slug" \
  -c "model_reasoning_effort=\"$effort\"" \
  --sandbox read-only \
  --output-last-message "$response" \
  - <<'EOF'
Review the current diff for correctness regressions. Return findings with file and line references. Read only.
EOF
```

Workspace-write implementation or verification (only when authorized for the task):

```sh
response=$(mktemp)
codex exec \
  -c 'approval_policy="never"' \
  --skip-git-repo-check \
  --disable multi_agent \
  --disable multi_agent_v2 \
  --model "$codex_model_slug" \
  --sandbox workspace-write \
  --output-last-message "$response" \
  - <<'EOF'
Implement the requested fix in src/app.py and run the unit tests. Report changed files and test results.
EOF
```
