# Codex Release Updates

- When the user wants to update Codex, verify the official stable CLI version via `@openai/codex@latest` on npm and update Orchestra to the same release with `./codex-orchestra --update`.
- Preserve Orchestra's `/orchestra` panel, saved role assignments, and the terminal `codex` command setup. If the official release changed the TUI source layout, adapt the local patch, run the tests, and retry the update.
- Verify the built version before installing. After a successful install, check `codex --version` and the `/orchestra` panel in an interactive zsh shell. On build or compatibility errors, keep the existing installation intact and report the blocker.
