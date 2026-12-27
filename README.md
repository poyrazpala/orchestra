# Orchestra

Let one model lead and give the rest of the work to others. You talk to the **Chief**, which directs up to seven subagents on **Codex CLI**, **Antigravity (`agy`)**, **Claude Code (`claude`)**, and **OpenCode (`opencode`)**, checks their results, and sends corrections back. You choose the model of every role. Orchestra can also run a written task plan from the terminal and collect the results in one place.

## Quick Start

Clone the repository and run the commands below from the repository root (Python 3.10+ required, on Windows 3.12.4+; see [Windows](#windows) for the commands there):

- **Codex** tasks use the `codex` CLI signed in with your ChatGPT account.
- **Antigravity** tasks use the `agy` CLI signed in with your Antigravity account.
- **Claude** tasks use the `claude` CLI, version 2.1.259 or later, signed in with your own Claude account or an API key.
- **OpenCode** tasks use the `opencode` CLI (dedicated to the `execution` role, using the models available in your local `opencode models` catalog).

```sh
./orchestra plan plan.json 'Inspect the project and suggest priority improvements'
./orchestra models codex
./orchestra models antigravity
./orchestra models opencode
./orchestra models claude
./orchestra configure plan.json
./orchestra run plan.json --dry-run
./orchestra run plan.json -j 2
```

- `plan` inspects the workspace read-only while breaking your goal into subtasks. It targets the current directory by default. Pass `--workspace DIR` to target another project. With `--role-models`, planner model precedence is `--model MODEL`, saved Codex `chief`, saved Codex `reasoning`, then `gpt-6.2-astra`. A saved Chief assignment is recorded in the plan's top-level `chief` field. Use `./orchestra new sample.json` to generate a starter plan.
- `configure` interactively edits each task's provider and model (press Enter to keep the current value).
- `run --dry-run` previews task routing, read/write mode, dependencies, and Antigravity file inputs without invoking any model.
- `run` saves task outputs and a `summary.json` under `.orchestra/runs/` next to the plan file. Pressing Ctrl-C or closing the terminal stops every running agent and marks the unfinished tasks as `interrupted`. If the plan specifies a Chief, each task result waits for Chief approval before dependent tasks can start or the result can be delivered. A rejection marks the task as failed and blocks its dependents.
- `run --resume` goes on with the newest run of the same plan, also after a crash or a killed process. Successful tasks are not run again (see [Resuming a Run](#resuming-a-run)). Add `--dry-run` to see which tasks would run.

## Native `/orchestra` Command in Codex

Build the patched local Codex CLI to get a native `/orchestra` TUI panel. On macOS this requires Git, npm, `rustup`, Xcode Command Line Tools, and internet access. The updater checks the official Codex CLI `latest` release, builds it with the Orchestra patch, and installs the verified binary under `.orchestra/native/codex`. Next to it goes the official `codex-code-mode-host` of the same release, a download of about 20 MB without which newer models cannot run commands. [Windows](#windows) needs other build tools. Temporary upstream `source*` checkouts and Cargo `target/` build directories are removed automatically after the verified binary is installed (set `ORCHESTRA_KEEP_BUILD_CACHE=1` to keep them during local development).

```sh
./orchestra update
./orchestra
```

`orchestra` is the only program. Without a command, or as `orchestra codex`, it opens this Codex in the current folder and passes every further argument on to it. `orchestra build` builds the panel again without looking for a new release, and `orchestra --help` lists the other commands.

Interactive launches check for updates in the background once every 24 hours or sooner if the official CLI on `PATH` was updated. Run `./orchestra update` to check immediately or retry a failed build. The next launch uses the updated binary after the build succeeds. Build errors are recorded in `.orchestra/native/update.log` for background checks. If a release changes the TUI source layout, follow `AGENTS.md` to update the patch while the existing binary stays available.

Type `/orchestra` and press Enter inside Codex to open the role-model panel. From top to bottom, the eight roles are **Chief** (saved under the `chief` JSON key), **Reasoning**, **Execution**, **Debugging**, **Testing**, **Research**, **Image Generation**, and **Computer Use**, followed by **Kaydet** and **Kayıtlı model setleri**. The provider picker shows static role-aware model suggestions, and **Kayıtlı model setleri** lets you preview and activate saved benchmark sets or switch back to **Manuel**. Navigate with arrow keys, press Enter to select, and Esc to close. Rust panel sources live in `native/`. `/orchestra usage` and `/orchestra doctor` show the output of these commands in the chat instead of the panel; any other text after `/orchestra` is kept as your request.

### The Chief and Its Subagents

The Chief works like a senior engineer. It answers you, does small jobs itself, gives larger ones to the matching role, judges each result by its evidence, and sends corrections to the same agent. Where it runs decides what your open chat does:

| Chief | Your open chat |
| --- | --- |
| On the tool you are using | Is the Chief. In Codex the chat switches to the Chief's model and effort, and roles on Codex become native subagents of the chat. |
| On another tool, such as a Gemini Chief in a Codex chat | Passes each of your messages on to the Chief's own session and shows its answer unchanged. The Chief directs all agents from there. |
| Not assigned | Leads with its own model. |

Every role keeps **one session per chat**. A follow-up or a correction continues it, so no agent has to read the project again and you do not pay for a new start each time. The chat gets its instructions once, out of sight, and again only after the roles change or a long chat was summed up. Chat titles, resumed chats, and earlier prompts that you edit show only your own words.

Two commands carry the messages. The models run them inside a Codex, Antigravity, or Claude Code chat, which also identifies the sessions:

```sh
./orchestra agent testing 'Run the unit tests and report the failures' --write
./orchestra chief --write
```

- `agent` gives a role a message. The agent may change files and run commands only with `--write`. `--new` starts a fresh session for unrelated work.
- `chief` takes your latest message to a Chief on another tool, runs the agents it asks for, and prints its answer.
- Codex asks for your approval the first time, because the providers can only be reached from outside its sandbox. You can allow each command permanently in that dialog.
- Esc stops these commands and every agent they started. Their sessions stay open, so your next message continues the work. Native Codex subagents keep working after Esc, as they do without Orchestra. In Antigravity a command that runs longer than ten seconds becomes a background task, and in Claude Code these commands always run in the background. Stop them there with `/tasks`.
- If you start one tool from inside a chat of another, both chats are visible to the command. `--host codex`, `--host antigravity`, or `--host claude` names the right one.
- The sessions are recorded under `~/.orchestra/chats/` and forgotten after 30 days without use.

**A role can have a fallback model** for when the quota of its own is spent. You choose it; Orchestra never picks one. It cannot be the model of the role itself, whatever the effort, and it is removed when the role gets that model.

```sh
./orchestra roles set execution antigravity gemini-4-carbon-high --fallback --host claude
./orchestra roles unset execution --fallback --host claude
```

- The fallback takes over only when the provider reports a limit and its quota is measured as spent. A passing rate limit and other errors come back as before. OpenCode has no quota to measure, so only a message that says that a limit or quota is used up counts there.
- The fallback has a session of its own and does not know the earlier messages. If the model that has worked so far did something in this chat, the message comes back and the Chief is asked to tell the whole task anew. The same happens on the way back once the quota is new, and to every message to the role that was already on its way. `--new` skips this.
- Each answer of a fallback ends with a line that says so.
- `--host codex` is allowed here, for the roles that a Codex chat runs with `orchestra agent`. Native Codex subagents and the Chief have no fallback.

**A role can have a partner model** that answers beside it, so that the Chief gets two opinions on the same question and combines them. Two models spend two quotas.

```sh
./orchestra roles set reasoning antigravity gemini-4-neon-high --partner --host claude
./orchestra roles unset reasoning --partner --host claude
```

- A message without `--write` goes to both at the same time. Each has a session of its own, and the answer shows both under a line that names the model. If one fails or its quota is spent, the other answers alone and a line says why.
- A `--write` message goes to the model of the role only, because two models must not change the same files at once.
- A model that did not get a message that the other one answered receives it in front of its next one about the same project (the last 10 are kept, up to 8,000 characters). `--new` drops them and both sessions.
- `chief` and `computer_use` cannot have a partner, and a partner cannot be the model of the role. A fallback that is the same model as the partner is not run a second time for a message without `--write`.
- `--host codex` is allowed, for roles that a Codex chat runs with `orchestra agent`. Native Codex subagents have no partner, and the panel does not show partners.

A session grows with every message, and each step reads all of it again. Once a step of an agent reads more than 100,000 tokens, Orchestra adds a line to its answer that says so, and again after another 50,000, so that the Chief can start unrelated work with `--new`.

Two safeguards do not depend on what an agent says or remembers:

- **Changed files are measured.** After every `--write` message in a Git repository, Orchestra compares the project before and after and adds the changed files to the agent's answer, also when the agent failed halfway. The Chief sees at once when an agent reports an edit that never happened. Ignored files are not checked.
- **Git commands that lose work are blocked.** Codex, Antigravity, and Claude Code keep agents out of `.git` with their own sandbox. OpenCode has no sandbox, so Orchestra adds deny rules for commands such as `git reset --hard`, `git clean`, and a forced push to your own OpenCode settings. The rules read the text of a command: they stop a careless agent, not a script that hides the command.

### Check the Installation, Usage, and Quotas

```sh
./orchestra doctor
./orchestra usage --days 7
./orchestra watch
```

None of these commands calls a model.

- `watch` shows each agent that works on a message: how long it has been at it, its model, and its latest step, such as the file it reads or the command it runs. It also lists the messages that ended in the last hour. It redraws every second until Ctrl-C; `--once`, or output into a pipe, prints it once. After two minutes without news from an agent it says so, but stops nothing.
- `doctor` checks the CLIs, the patched Codex and its `codex-code-mode-host`, the saved roles and whether their models are still offered, the Antigravity and Claude Code hooks, the skill links, and the remaining quotas. It names a fix for each problem and exits with 1 if Orchestra cannot work.
- `usage` adds up messages, tokens, and time per role and model, and shows the remaining Codex, Antigravity, and Claude quotas. Add `--json` for the totals alone. It covers the messages sent with `agent` and `chief`. The open chat itself, native Codex subagents, and `orchestra run` are not included.
- The counts come from `~/.orchestra/usage.jsonl`, which holds no message text. You can delete it at any time. If Codex does not tell its present quota, `usage` shows the one it noted after its last answer on this computer, with the time.

### When an Agent Is Blocked

Orchestra starts other tools, and each of them has limits of its own. A blocked step is not an error in your roles. These are the known cases:

| What happens | Why | What you can do |
| --- | --- | --- |
| Claude Code refuses `orchestra agent ... --write` with `Blocked by auto mode`, often with the reason *Undermining Oversight* | In [auto mode](https://code.claude.com/docs/en/auto-mode-config) a classifier judges every command. An agent that changes files on its own can look like work without your control. `orchestra chief --write` can be refused for the same reason. | See [below](#claude-code-auto-mode). The Chief can also do the work itself. |
| An agent cannot reach its model from the chat | The sandbox of Codex or Claude Code cuts the network. | Let the chat run `orchestra agent` and `orchestra chief` outside the sandbox when it asks. |
| `npm install`, `pip install`, or a download fails in a `--write` agent | Agents on Claude, and on Codex by default, run commands without a network. | Install packages yourself or let the Chief do it, then continue with the same agent. |
| An agent cannot commit | Codex, Antigravity, and Claude Code keep agents out of `.git`. | Commit from the open chat or your terminal. |
| An Antigravity agent answers that a tool needed permission, or ends with an empty answer | It runs without a window, so nobody can be asked. | Send the step to another role or do it in the chat. |
| A model fails at its first message, such as Fable with *requires usage credits* | Your plan does not include it, although the CLI lists it. | Assign another model to the role. |
| Every message to a provider fails | Its quota is spent. | `./orchestra usage` shows when it starts anew. A [fallback model](#the-chief-and-its-subagents) keeps a role working meanwhile. |

#### Claude Code Auto Mode

Whether agents may work without a question is your decision, so Orchestra never changes this setting. You can:

- **Approve single calls.** Open `/permissions`, select **Recently blocked**, and press `r` on the command. The retry is checked again and can be refused again.
- **Leave auto mode** with Shift+Tab. Claude Code then asks you before each call.
- **Allow the command for good** with a rule in `~/.claude/settings.json`. Use the full path of your checkout:

  ```json
  {"permissions": {"allow": ["Bash(/path/to/orchestra/orchestra agent *)"]}}
  ```

  On Windows the command starts with Python, so the rule needs both paths as they stand in the refused command, for example `Bash(C:/path/to/python.exe C:/path/to/orchestra/orchestra agent *)`. If the refused call used the PowerShell tool, write `PowerShell(...)` instead of `Bash(...)`.

  Claude Code reads such a rule before the classifier. From then on nobody checks what the agents are told, so choose this only for projects where you would let them work alone. The limits in the table and the [two safeguards](#the-chief-and-its-subagents) stay in place.

### Persistent Role Models & Provider Scope

Choose a role, then pick a provider, model, and effort level. Model catalogs are read live from the installed CLIs. The Claude models are the aliases `fable`, `opus`, `sonnet`, and `haiku`, which always stand for the newest version. The list and the table of roles say which one that is, for example `opus` (Opus 5.6):

| Provider | CLI | Supported Roles | Notes |
| --- | --- | --- | --- |
| **Codex CLI** (`codex`) | `codex exec` | All roles | Supports read-only and workspace-write tasks plus effort selection |
| **Antigravity CLI** (`agy`) | `agy -p` | All roles | Read-only tasks use isolated plan mode. Explicit write tasks use auto mode inside the workspace sandbox. |
| **OpenCode CLI** (`opencode`) | `opencode run --standalone` | `execution` only | Lists models from `opencode models` with no effort prompt. Write tasks use `--auto`; other tasks run under an agent that can only read. |
| **Claude Code** (`claude`) | `claude -p` | All except `image_generation` and `computer_use` | Runs in restricted mode without your hooks, plugins, and MCP servers. Read-only tasks can only read and search the project. Write tasks run commands in Claude Code's sandbox: no network, no writes outside the project or to `.git`. Only `research` may open web pages. |

Agents on Codex and Claude Code run with the usage statistics of these tools turned off, because both send them after the answer and make it wait up to 2 seconds. Your own chats keep their setting.

Selecting **Kaydet** (Save) persists your role assignments to Codex user settings, hands the open chat over to the Chief, and applies to future sessions, which start with the Chief's model. To clear a role, open it, choose **Atamayı kaldır**, and save. A [fallback model](#the-chief-and-its-subagents) for a role is set with `orchestra roles`, not in the panel. Any explicit model specified in a prompt overrides the saved role assignment. Codex started with `--model` keeps that model until you save roles again.

**Chief** (`chief`) and **Computer Use** are optional roles. The Chief runs on **Codex**, **Antigravity** (including Gemini models), or **Claude Code**, Computer Use on Codex or Antigravity.

Claude cannot take two roles. It has no tool that generates images. It can control a computer, but [only in an interactive chat](https://code.claude.com/docs/en/computer-use), while Orchestra starts its agents in the background with `claude -p`. For such work on macOS, turn on `computer-use` under `/mcp` in your own Claude Code chat instead of assigning the role.

Antigravity supports all eight roles. Execution tasks can use it for workspace edits when the plan explicitly sets `"write": true`. Those tasks run in Antigravity `auto` mode with the terminal sandbox enabled: workspace edits are allowed and safe commands run in the sandbox; operations outside that policy can still require approval. Tasks without `write: true` remain read-only, use plan mode, and receive only the files listed in `files`, staged in a temporary directory. They cannot run commands or read your home folder. A write task cannot also use `files`. Image generation through `orchestra run` needs a task with `"write": true`, because plan mode only describes the image.

- User instructions and permissions take precedence over Chief decisions.
- Computer Use requires access to an interactive UI tool. Work on the same screen runs sequentially, and the agent verifies the result in the interface.

### Auto-Pause on `/model`

On Codex, Antigravity (`agy`), and Claude Code, switching to a single model with `/model` after enabling Orchestra automatically pauses Orchestra so subsequent turns run purely on that selected model. Your saved roles stay, and chats that already received them are told to stop applying them:

- **In Codex:** `/model` pauses Orchestra. Open `/orchestra` and save again to resume. `/persistent` and `/goal` keep the current model and do not pause.
- **In Antigravity (`agy`):** `agy` uses an independent profile (`~/.orchestra/agy-orchestra.json`) that is off by default. Install the hook once; it puts the Chief in charge of the chat, checks your model choice before every model call, and pauses the profile until you invoke `/orchestra` again. A single prompt on another model (`/model MODEL PROMPT`) counts as a choice too:

```sh
./orchestra hook install --host antigravity   # adds one entry to ~/.gemini/config/hooks.json and keeps your other hooks
./orchestra hook remove --host antigravity
```

The entry holds the full path of `hooks/agy_hook.py`. Run `./orchestra hook install --host antigravity` again after you move the checkout or update from a version that kept `agy_hook.py` in the root folder.

- **In Claude Code:** the hook described [below](#orchestra-in-claude-code) pauses the Claude Code profile and tells you so. A change that Claude Code makes itself, such as a fallback to another model, does not pause anything.

### Role Benchmarks & Saved Model Sets

Use `./benchmark/orchestra-benchmark` (or `python3 -m benchmark`) to compare up to 3 candidate models per role (`chief`, `reasoning`, `execution`, `debugging`, and `testing`) across 3 synthetic read-only fixtures (requiring at least 2/3 correct answers to qualify) and save derived **Kalite**, **Token**, **Ekonomik**, and **Optimize** sets to `$ORCHESTRA_HOME/benchmark-results.json` (default `~/.orchestra/benchmark-results.json`):

```sh
./benchmark/orchestra-benchmark run [--rates rates.json] candidates.json
./benchmark/orchestra-benchmark show [--json]
./benchmark/orchestra-benchmark optimize
./benchmark/orchestra-benchmark check-catalog
```

- `show` reads the saved benchmark record offline; `check-catalog` compares current provider catalogs against the saved fingerprint without invoking models or modifying saved sets.
- **Optimize** first filters by correctness. It selects each provider's finalist with equal weights for elapsed time and reported tokens. It uses elapsed time to compare finalists from different providers. Run `optimize` to add or refresh this set from the saved benchmark without calling any models.
- These three questions per role hardly tell good models apart. [Sets from the hard tasks](#sets-from-the-hard-tasks) use a stricter rule.
- Inside Codex, `/orchestra` → **Kayıtlı model setleri** lets you preview a saved set merged over any unmeasured roles from your manual profile (`$CODEX_HOME/orchestra-role-models.json`). Selecting **Kaydet** writes the active snapshot to `$CODEX_HOME/orchestra-active-set.json` without overwriting the manual profile; choosing **Manuel** and saving removes the active overlay and restores your manual assignments.

### Full GPT, Gemini and Claude matrix

`./benchmark/orchestra-matrix plan` reads the Codex, Antigravity and Claude Code catalogs and prints the maximum call count. It runs zero model calls. The matrix includes the efforts advertised per GPT and Claude model and counts a Gemini variant with a fixed effort once. It covers the five roles listed above.

```sh
./benchmark/orchestra-matrix plan
# Example budget for a catalog with 90 model and effort combinations.
./benchmark/orchestra-matrix run --max-calls 1530 --json
# Resume the same checkpoint or publish its completed results to /orchestra.
./benchmark/orchestra-matrix run --max-calls 1530 --publish
# Compare only the providers or models that you name.
./benchmark/orchestra-matrix run --max-calls 405 --only claude:opus --only claude:sonnet --only claude:haiku
```

Use the call limit printed by your own plan. A live run uses the CLI sessions and their provider quotas. The screen runs the three standard cases once per candidate. Up to three candidates per role advance to four runs of three separate finalist cases. Publishing requires at least 14 correct answers across the 15 trials for a candidate. The JSON report includes input, output and total tokens, median and p90 elapsed time, and provider errors. Missing measurements appear as `null`. Add `--rates rates.json` to report estimated USD costs where available.

The default checkpoint is `$ORCHESTRA_HOME/benchmark-matrix-checkpoint.json` (default `~/.orchestra`). Rerun with the same catalogs, rates, timeout and checkpoint to resume. An interrupted call is counted in the budget and recorded as interrupted. When a provider reports a spent quota, the run stops without recording that call; run the same command again after the limit resets. The per-call timeout defaults to 180 seconds and can be set with `--timeout-seconds`. Use `--checkpoint PATH` with a new path to collect a fresh set of samples. A selection made with `--only` has a checkpoint of its own next to the default one. Leave out a model that your plan does not include, because its first call stops the run like a spent quota. Only `--publish` writes the qualified sets to `benchmark-results.json`. The panel can then preview and activate those sets.

The models of the matrix and of the hard tasks work without tools, subagents, and your global instructions, such as `~/.codex/AGENTS.md`. Codex and Antigravity have no setting for the last one, so on macOS its sandbox hides these files from them. On other systems both still read them.

### Hard Tasks

The questions of the matrix are short, and good models answer nearly all of them. `./benchmark/orchestra-hard` gives a model two harder tasks for each of the five roles:

| Role | Tasks |
| --- | --- |
| `chief` | `plan`: shortest schedule for three agents and ten jobs; `log`: the state of eight work items from a log of commits, tests, reviews and reverts |
| `reasoning` | `counting`: four exact counting problems; `houses`: a logic puzzle in which one of thirteen statements is false |
| `execution` | `stock`: rework a small program to support expiry dates, reservations and returns; `merge`: a three-way merge of JSON documents |
| `debugging` | `queue` and `calc`: find nine mistakes in each program, of which the report names only three |
| `testing` | `limiter` and `share`: write tests that accept the right program and reject twenty wrong ones |

```sh
./benchmark/orchestra-hard list
./benchmark/orchestra-hard run --max-calls 2 --candidate execution=claude:sonnet:medium
# Only the finalists of a finished matrix run, each in its own role
./benchmark/orchestra-hard run --max-calls 30 --finalists ~/.orchestra/benchmark-matrix-checkpoint.json
./benchmark/orchestra-hard show
```

A model gets the files of a program in its message and returns the finished files. It has no tools and cannot change anything on your computer. The score is the share of the hidden checks that pass. They run the returned code in the macOS sandbox, without network, other programs, your home folder, or writing outside a temporary folder; with another system or a Python older than 3.12 only `list` and `show` work. The results and answers are saved in `~/.orchestra/benchmark-hard.json`, and answers that are there already are not asked again. `--repeats` asks every task several times, and `--parallel` makes up to four calls at the same time. These tasks use far more of your quota than the matrix, so start with one `--task`.

#### Sets from the hard tasks

`publish` builds the four sets of the `/orchestra` panel from the saved answers and calls no model. It replaces the sets in `benchmark-results.json`:

```sh
./benchmark/orchestra-hard publish --matrix ~/.orchestra/benchmark-matrix-checkpoint.json --rates rates.json
```

A model takes part in a role when it did both hard tasks at least twice and got at least 14 of 15 easy questions right. A model that only had the three questions of the first round needs all three.

| Set | Choice for each role |
| --- | --- |
| **Kalite** | the largest share of passed checks, then the shortest time |
| **Token** | the fewest output tokens |
| **Ekonomik** | the lowest estimated API price of input and output |
| **Optimize** | the best score within each provider (60% correct answers, 20% time, 20% output tokens), then the fastest of these models |

The last three only consider models that are at most 7 points behind the best one, which is about one mistake in four answers. Nothing here measures `research`, `image_generation`, and `computer_use`, so Optimize keeps what it had for them. `--matrix` and `--results` can be repeated when the answers are in several files. Without `--rates`, **Ekonomik** stays empty. The file holds the prices per million tokens in USD:

```json
{"currency": "USD", "models": {"claude:opus": {"input_usd_per_1m": 4, "output_usd_per_1m": 20}}}
```

### Benchmark Results and Suggested Roles

The Claude aliases stood for Opus 5.6, Sonnet 5.6, and Haiku 5.5. Three finalists per role and provider also did the [hard tasks](#hard-tasks) of their role, each task twice. Below every model are its share of passed checks and its average time per hard task:

| Role | Suggestion | Cheaper | On Gemini | On GPT |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `xhigh`<br>100%, 14 s | `opus` `low`<br>100%, 11 s | `gemini-4-hydrogen-low`<br>100%, 15 s | `gpt-6.1-terra` `low`<br>100%, 17 s |
| `reasoning` | `opus` `medium`<br>100%, 31 s | `sonnet` `low`<br>94%, 29 s | `gemini-helium-low`<br>88%, 25 s | `gpt-6-sol` `low`<br>88%, 64 s |
| `execution` | `sonnet` `medium`<br>100%, 24 s | – | `gemini-4-carbon-low`<br>100%, 22 s | `gpt-6.3-astra` `medium`<br>100%, 33 s |
| `debugging` | `opus` `medium`<br>100%, 49 s | `sonnet` `medium`<br>100%, 49 s | `gemini-4-carbon-low`<br>97%, 37 s | `gpt-6.2-sol` `low`<br>94%, 49 s |
| `testing` | `opus` `medium`<br>96%, 37 s | – | `gemini-helium-low`<br>88%, 20 s | `gpt-6.3-astra` `medium`<br>75%, 34 s |

The same answers give these [sets](#sets-from-the-hard-tasks), with the list prices of the three providers for **Ekonomik**:

| Role | Kalite | Token | Ekonomik | Optimize |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `low` | `gpt-6.1-terra` `low` | `haiku` `low` | `opus` `low` |
| `reasoning` | `opus` `medium` | `opus` `medium` | `sonnet` `low` | `opus` `medium` |
| `execution` | `gemini-helium-low` | `gpt-6.3-astra` `medium` | `gpt-6.2-sol` `medium` | `gemini-helium-low` |
| `debugging` | `sonnet` `medium` | `gpt-6.2-sol` `low` | `gpt-6.2-sol` `low` | `gemini-4-carbon-low` |
| `testing` | `opus` `medium` | `opus` `medium` | `opus` `medium` | `opus` `medium` |

- The benchmark has no tasks for `research`, `image_generation`, and `computer_use`.
- `opus` `medium` passed every check in reasoning and debugging and was the best in testing. For the `chief`, `opus` `low` was just as correct and a little faster; `xhigh` is the suggestion because the Chief also judges the work of the others, which no task here measures.
- `gemini-4-carbon-low` was the most accurate Gemini model in reasoning too (94%), but it took 193 seconds per task.
- The GPT finalists for `execution` and `testing` were light Luna models, because the matrix picks by speed and tokens once the answers are correct. So `gpt-6.3-astra` and `gpt-6.2-sol` with `medium` did the hard tasks of `execution`, `debugging`, and `testing` as well. Both solved the execution tasks every time.
- **`testing` is the weakest role of GPT.** `gpt-6.3-astra` found every mistake in three of its four answers. The fourth broke the limit of 70 lines and counts as 0%, and so did two answers of `gpt-6.2-sol`.
- Four answers per row are few. Small differences between two models mean nothing.

The score is 60% correct answers, 20% time, and 20% output tokens. The hard tasks count for 70% of each part and the easy questions of the matrix for 30%, which are 15 per role for a finalist and three for the two added GPT models. Time and tokens are measured against the best model of the same role and provider, so **do not compare scores between the providers**. The calls to Codex and Antigravity still carried the global instructions of the computer they ran on, those to Claude did not.

Codex had a shell when it answered the easy questions for the first time, unlike the other two. The seven rows of the GPT sheet with answers of more than one step were therefore asked again without tools, and every answer was correct again. The answers came more slowly that time, which cost some of these rows up to three points. In the answers that were looked at, the extra step was no command but a failed attempt to start a subagent. The finalists were chosen from the first answers.

<details>
<summary>Score sheet of the Claude models</summary>

| Role | Model | Easy | Hard | Time | Output tokens | Score |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `chief` | `opus` `low` | 100% | 100% | 11 s | 1152 | 100 |
| `chief` | `opus` `xhigh` | 100% | 100% | 14 s | 1664 | 93 |
| `chief` | `haiku` `low` | 100% | 100% | 26 s | 5287 | 77 |
| `reasoning` | `opus` `medium` | 100% | 100% | 31 s | 3612 | 96 |
| `reasoning` | `sonnet` `low` | 100% | 94% | 29 s | 3869 | 88 |
| `reasoning` | `sonnet` `high` | 100% | 100% | 46 s | 7434 | 82 |
| `execution` | `opus` `low` | 87% | 100% | 26 s | 3185 | 97 |
| `execution` | `sonnet` `medium` | 100% | 100% | 24 s | 3583 | 95 |
| `execution` | `haiku` `medium` | 80% | 100% | 54 s | 13406 | 72 |
| `debugging` | `opus` `medium` | 100% | 100% | 49 s | 6062 | 100 |
| `debugging` | `sonnet` `medium` | 100% | 100% | 49 s | 7005 | 92 |
| `debugging` | `opus` `xhigh` | 100% | 96% | 91 s | 11062 | 81 |
| `testing` | `opus` `medium` | 100% | 96% | 37 s | 4072 | 88 |
| `testing` | `haiku` `low` | 100% | 80% | 51 s | 12073 | 69 |
| `testing` | `sonnet` `low` | 100% | 25% | 20 s | 2685 | 64 |

</details>

<details>
<summary>Score sheet of the Gemini models</summary>

| Role | Model | Easy | Hard | Time | Output tokens | Score |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `chief` | `gemini-4-hydrogen-low` | 100% | 100% | 15 s | 3185 | 95 |
| `chief` | `gemini-4-carbon-low` | 100% | 100% | 34 s | 3455 | 90 |
| `chief` | `gemini-4-hydrogen-medium` | 100% | 100% | 25 s | 6101 | 82 |
| `reasoning` | `gemini-helium-low` | 100% | 88% | 25 s | 6439 | 89 |
| `reasoning` | `gemini-4-carbon-low` | 100% | 94% | 193 s | 22447 | 77 |
| `reasoning` | `gemini-4-hydrogen-low` | 100% | 81% | 74 s | 16886 | 71 |
| `execution` | `gemini-4-carbon-low` | 100% | 100% | 22 s | 2170 | 93 |
| `execution` | `gemini-helium-low` | 100% | 100% | 14 s | 3314 | 90 |
| `execution` | `gemini-4-hydrogen-low` | 100% | 100% | 18 s | 3944 | 85 |
| `debugging` | `gemini-4-carbon-low` | 100% | 97% | 37 s | 3544 | 92 |
| `debugging` | `gemini-helium-low` | 100% | 93% | 25 s | 6520 | 84 |
| `debugging` | `gemini-4-hydrogen-low` | 100% | 85% | 22 s | 5582 | 84 |
| `testing` | `gemini-4-carbon-low` | 100% | 58% | 16 s | 1464 | 81 |
| `testing` | `gemini-helium-low` | 100% | 88% | 20 s | 4868 | 78 |
| `testing` | `gemini-helium-medium` | 100% | 74% | 60 s | 15728 | 61 |

</details>

<details>
<summary>Score sheet of the GPT models</summary>

| Role | Model | Easy | Hard | Time | Output tokens | Score |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `chief` | `gpt-6.1-terra` `low` | 100% | 100% | 17 s | 434 | 93 |
| `chief` | `gpt-6-sol` `low` | 100% | 94% | 14 s | 591 | 91 |
| `chief` | `gpt-5.6-luna` `low` | 100% | 72% | 22 s | 1069 | 74 |
| `reasoning` | `gpt-6-sol` `low` | 100% | 88% | 64 s | 3378 | 74 |
| `reasoning` | `gpt-5.6-luna` `high` | 93% | 81% | 332 s | 18282 | 62 |
| `reasoning` | `gpt-6.1-terra` `low` | 100% | 12% | 24 s | 521 | 56 |
| `execution` | `gpt-6.3-astra` `medium` | 100% | 100% | 33 s | 1258 | 89 |
| `execution` | `gpt-6.2-sol` `medium` | 100% | 100% | 40 s | 1550 | 87 |
| `execution` | `gpt-6-luna` `low` | 60% | 84% | 28 s | 1366 | 85 |
| `execution` | `gpt-6-luna` `medium` | 60% | 78% | 29 s | 1443 | 81 |
| `execution` | `gpt-5.6-luna` `max` | 87% | 100% | 298 s | 16406 | 64 |
| `debugging` | `gpt-6.2-sol` `low` | 100% | 94% | 49 s | 2280 | 90 |
| `debugging` | `gpt-6-sol` `low` | 100% | 91% | 47 s | 2425 | 90 |
| `debugging` | `gpt-6.3-astra` `medium` | 100% | 97% | 73 s | 3330 | 88 |
| `debugging` | `gpt-5.6-luna` `low` | 87% | 77% | 47 s | 2455 | 82 |
| `debugging` | `gpt-6.2-sol` `medium` | 100% | 93% | 78 s | 3621 | 81 |
| `testing` | `gpt-6-luna` `low` | 73% | 39% | 15 s | 673 | 69 |
| `testing` | `gpt-6.3-astra` `medium` | 100% | 75% | 34 s | 1264 | 69 |
| `testing` | `gpt-6-luna` `medium` | 73% | 24% | 15 s | 684 | 60 |
| `testing` | `gpt-6.2-sol` `medium` | 100% | 50% | 41 s | 1839 | 54 |
| `testing` | `gpt-5.6-luna` `low` | 100% | 24% | 31 s | 1575 | 48 |

</details>

Every Claude and Gemini model also answered the same 30 easy questions, six for each of the five roles. These two tables compare speed and token use: time and output tokens have the same weight, 100 is the best possible value within one table, and a candidate with a wrong or missing answer gets no score. All 53 combinations of GPT model and effort answered their 15 screening questions correctly, with a shell at hand. Claude Fable is missing because it needed paid usage credits on the plan in use.

<details>
<summary>All Claude results</summary>

| Model | Effort | Correct | Median time | Output tokens | Score |
| --- | --- | ---: | ---: | ---: | ---: |
| `opus` | `medium` | 30/30 | 2.0 s | 26 | 100 |
| `opus` | `high` | 30/30 | 2.0 s | 32 | 90 |
| `opus` | `xhigh` | 30/30 | 2.1 s | 39 | 82 |
| `sonnet` | `medium` | 30/30 | 2.1 s | 45 | 75 |
| `sonnet` | `xhigh` | 30/30 | 2.4 s | 110 | 53 |
| `opus` | `max` | 30/30 | 2.7 s | 88 | 51 |
| `sonnet` | `max` | 30/30 | 3.1 s | 215 | 38 |
| `opus` | `low` | 29/30 | 2.0 s | 26 | – |
| `sonnet` | `low` | 29/30 | 2.1 s | 35 | – |
| `sonnet` | `high` | 29/30 | 2.3 s | 71 | – |
| `haiku` | `xhigh` | 29/30 | 2.8 s | 240 | – |
| `haiku` | `max` | 29/30 | 3.9 s | 578 | – |
| `haiku` | `low` | 28/30 | 2.1 s | 107 | – |
| `haiku` | `medium` | 27/30 | 2.2 s | 133 | – |
| `haiku` | `high` | 27/30 | 2.4 s | 167 | – |

</details>

<details>
<summary>All Gemini results</summary>

| Model | Correct | Median time | Output tokens | Score |
| --- | ---: | ---: | ---: | ---: |
| `gemini-4-carbon-low` | 30/30 | 5.6 s | 22 | 86 |
| `gemini-helium-low` | 30/30 | 4.1 s | 164 | 57 |
| `gemini-4-hydrogen-low` | 30/30 | 4.1 s | 188 | 56 |
| `gemini-helium-medium` | 30/30 | 4.6 s | 235 | 49 |
| `gemini-4-hydrogen-medium` | 30/30 | 4.9 s | 358 | 44 |
| `gemini-helium-high` | 30/30 | 5.4 s | 496 | 40 |
| `gemini-4-neon-low` | 30/30 | 6.3 s | 234 | 37 |
| `gemini-4-hydrogen-high` | 30/30 | 6.2 s | 780 | 34 |
| `gemini-4-neon-medium` | 30/30 | 6.9 s | 343 | 33 |
| `gemini-helium-xhigh` | 30/30 | 7.0 s | 945 | 30 |
| `gemini-4-neon-high` | 30/30 | 8.0 s | 604 | 27 |
| `gemini-4-carbon-medium` | 30/30 | 8.9 s | 558 | 25 |
| `gemini-4-neon-xhigh` | 30/30 | 11.4 s | 1238 | 19 |
| `gemini-pro-orchestrator` | 30/30 | 11.7 s | 1260 | 18 |
| `gemini-pro-orchestrator-neon` | 30/30 | 13.2 s | 1373 | 16 |
| `gemini-4-carbon-high` | 29/30 | 22.2 s | 2019 | – |
| `gemini-4-hydrogen-xhigh` | 28/30 | 14.1 s | 3924 | – |

The times come from the 15 screening questions, because the network was slow during a part of the final questions. `gemini-4-carbon-high` gave no wrong answer, but one call passed the limit of 180 seconds.

</details>

## Bidirectional Orchestra from Antigravity (`agy`)

Antigravity sessions keep an independent Orchestra profile separate from Codex. Typing `/orchestra` in Antigravity (`agy`) displays the live 8-role assignments Markdown table and status directly in chat so roles can be viewed and updated conversationally without Codex's TUI panel. After `./orchestra hook install --host antigravity`, a chat that runs the Chief's model is the Chief; select that model with `/model` before you activate the roles. A chat on any other model passes your messages on to the Chief's own session.

To use `/orchestra` in Antigravity and the delegation skills in both tools, symlink the bundled skills into `~/.agents/skills`:

```sh
mkdir -p "$HOME/.agents/skills"
for skill in orchestra antigravity-delegation codex-delegation opencode-delegation; do
  target="$HOME/.agents/skills/$skill"
  if [[ ! -e "$target" && ! -L "$target" ]]; then
    ln -s "$(pwd -P)/.agents/skills/$skill" "$target"
  fi
done
```

Manage Antigravity's independent role profile from the terminal with `orchestra roles`. Inside a Claude Code chat the same commands mean the Claude Code profile unless you add `--host antigravity`:

```sh
./orchestra roles show
./orchestra roles set execution opencode opencode/big-pickle
./orchestra roles set execution codex gpt-5.4 --effort high
./orchestra roles set reasoning antigravity gemini-4-neon-high
./orchestra roles set reasoning codex gpt-5.4 --fallback
./orchestra roles pause --reason model
./orchestra roles resume
./orchestra roles clear
```

## Orchestra in Claude Code

Claude Code needs no patched build. Register the hook and link the skill once:

```sh
./orchestra hook install --host claude
mkdir -p "$HOME/.claude/skills"
ln -s "$(pwd -P)/.agents/skills/orchestra" "$HOME/.claude/skills/orchestra"
```

- Orchestra stays off until you assign roles. Type `/orchestra` in a chat to see the table of the eight roles, and assign, pause, or clear them in your own words. Its profile (`~/.orchestra/claude-orchestra.json`) is independent of Codex and Antigravity.
- The same works from the terminal: `./orchestra roles --host claude set chief claude opus --effort high`.
- The hook adds the Chief's instructions to a chat once, and again after the roles change or a long chat was summed up. You do not see them. A chat that runs the Chief's model, or any chat while no Chief is assigned, is the Chief. Every other chat passes your messages on. To lead a chat with another model, select it with `/model` before you activate the roles.
- Claude Code asks for your approval the first time it runs `orchestra agent` or `orchestra chief`. You can allow the command permanently in that dialog. In auto mode it can refuse an agent with `--write` instead; see [When an Agent Is Blocked](#when-an-agent-is-blocked).
- The hook leaves `claude -p`, the Agent SDK, and subagents alone. It adds three entries to `~/.claude/settings.json` and keeps your other settings; `./orchestra hook remove --host claude` takes them out again. After you move the checkout, install it again.
- Roles on Claude use your own Claude plan or API key. If you offer Orchestra to other people as a product, Anthropic asks for API keys instead of plan sign-ins; see its [legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance).

## Using Orchestra in Codex

All four bundled skills live under `.agents/skills/`:

- `orchestra` (`.agents/skills/orchestra/SKILL.md`) explains the Chief and its subagents and manages the role assignments.
- `antigravity-delegation` (`.agents/skills/antigravity-delegation/SKILL.md`) delegates a single scoped Antigravity task through `.agents/skills/antigravity-delegation/scripts/delegate.py`; `--write` enables explicitly authorized workspace edits, while the default remains isolated and read-only.
- `codex-delegation` (`.agents/skills/codex-delegation/SKILL.md`) delegates a single scoped task to Codex from Antigravity.
- `opencode-delegation` (`.agents/skills/opencode-delegation/SKILL.md`) delegates a single implementation task to OpenCode.

In Codex, select `orchestra` from `/skills` or write `$orchestra ...` to apply task-specific overrides. Use `/orchestra` to save persistent role models. The delegation skills are for one-off tasks outside the roles, since every call starts a new session. They can be invoked directly: `$antigravity-delegation ...` runs the standalone `scripts/delegate.py` runner. By default it stages only explicitly listed workspace-relative `--file` inputs in an isolated temporary working directory. For an explicitly authorized edit, pass `--write`; do not combine it with `--file`. Follow up on a task with `--conversation <conversation_id>` to resume the same Antigravity session.

## Using `/orchestra` in Any Project

After running `./orchestra update` and symlinking the skills above, install a global symlink so you can use `orchestra` from any project directory:

```zsh
mkdir -p "$HOME/.local/bin"
orchestra_command="$HOME/.local/bin/orchestra"
if [[ ! -e "$orchestra_command" && ! -L "$orchestra_command" ]]; then
  ln -s "$(pwd -P)/orchestra" "$orchestra_command"
else
  printf '%s\n' "Target already exists: $orchestra_command"
fi
```

Ensure `~/.local/bin` is on your `PATH` (add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` if needed). To invoke the Orchestra-enabled build with the plain `codex` command in interactive shells, add this function to `~/.zshrc`:

```zsh
codex() {
  "$HOME/.local/bin/orchestra" codex "$@"
}
```

Reload with `source ~/.zshrc`, then run `codex` or `orchestra` inside any repository and type `/orchestra`. Subprocesses spawned by Orchestra continue to use the `codex` executable resolved from `PATH`.

### Windows

Orchestra runs natively on Windows, without WSL. Clone it, for example to `$HOME\orchestra`, and add two functions to your PowerShell profile (`notepad $PROFILE`):

```powershell
function orchestra { python "$HOME\orchestra\orchestra" @args }
function codex { orchestra codex @args }
```

Open a new terminal, then link the skills and register the hooks of the tools that you use. A junction needs no administrator rights:

```powershell
New-Item -ItemType Directory -Force "$HOME\.agents\skills", "$HOME\.claude\skills"
Get-ChildItem "$HOME\orchestra\.agents\skills" | ForEach-Object {
  New-Item -ItemType Junction -Path "$HOME\.agents\skills\$($_.Name)" -Target $_.FullName
}
New-Item -ItemType Junction -Path "$HOME\.claude\skills\orchestra" -Target "$HOME\orchestra\.agents\skills\orchestra"
orchestra hook install --host antigravity
orchestra hook install --host claude
orchestra doctor
```

- `orchestra.cmd` in the root folder starts the same program from cmd.exe and from the Codex panel. Put the folder on `PATH` to use it, but send messages through PowerShell: cmd.exe takes a text with quotes, `%`, or line breaks apart.
- `orchestra build` needs Git, `rustup`, and the *Desktop development with C++* workload of the Visual Studio Build Tools. It also fetches the two official programs of the Codex sandbox for Windows. Keep about 40 GB of disk space free; the build deletes its files at the end. On a GitHub machine it took 85 minutes.
- What a tool may do depends on its own sandbox. **Codex** has one on Windows and is the first choice for roles that write. The one of **Antigravity** needs a current Windows 11 (24H2 or later); without it Antigravity offers no `auto` mode, which roles that write use. **Claude Code** has none outside WSL2, so its roles can only read there. **OpenCode** has none on any system.
- A message to Antigravity or OpenCode can have about 32,000 characters, the limit of Windows for one command. Put longer texts into a file.
- Stopping a command ends every program that its agents have started, also when Orchestra itself is killed.

### Upgrading From the Old Name

The commands used to be `orkestra` and `codex-orchestra`, and the data was in `~/.orkestra`. To keep your roles and sessions:

1. Before you update the checkout, run `./orkestra hook remove --host antigravity` and `./orkestra hook remove --host claude` for the hooks that you use.
2. Update the checkout and run `mv ~/.orkestra ~/.orchestra` and, inside the checkout, `mv .orkestra .orchestra`.
3. Run `./orchestra build`, since the old panel looks for the old command, and then `./orchestra hook install` for the same tools.
4. Replace the `codex-orchestra` link and the `codex` function as shown above. Variables that began with `ORKESTRA_` now begin with `ORCHESTRA_`.

## Task Plan Reference

`workspace` is resolved relative to the plan file. Each entry in `tasks` contains `id`, `provider`, `model`, and `prompt`:

- `provider`: `codex`, `antigravity`, `opencode`, or `claude`.
- `depends_on`: list of task IDs that must finish first. Dependency outputs are injected as context into downstream prompts, even across different providers.
- `effort`: optional reasoning effort supported by the selected provider and model (not supported for `opencode`; optional for Antigravity models whose display name already pins an effort).
- `write`: set `true` for tasks that edit workspace files (supported by all providers; write tasks run exclusively without concurrent siblings). Antigravity writes run in `auto` mode with `--sandbox` from the workspace. Its user and sandbox permission rules still apply.
- `files`: Antigravity-only list of workspace-relative files copied into an isolated temporary directory for read-only review. Do not use it with `write: true`.
- `role`: optional task role tag (`reasoning`, `execution`, `debugging`, `testing`, `research`, `image_generation`, `computer_use`). Tasks using `opencode` with a `role` must use `execution`, and `claude` cannot take `image_generation` or `computer_use`. The supervisor is configured separately in the plan's top-level `chief` field.

A `computer_use` task can use Codex or Antigravity: Codex requires a successful call to the `cua_repl` MCP `js` tool and a verified `UI_OK` result, while Antigravity requires a `UI_OK` result verified in an interactive UI tool.

Independent read-only tasks run up to 2 at a time by default; override concurrency with `-j N`. Tasks with `write: true` run exclusively.

### Resuming a Run

`orchestra run PLAN --resume` opens a new run folder and takes over every result that still holds. It refuses to start while a run of the plan is still going on. A result holds if the task succeeded, its workspace, `prompt`, `depends_on`, `write`, `role`, `files`, the content of those files and the saved answer are unchanged, and all of its dependencies are taken over too. With a Chief, the result also needs the Chief's approval and an unchanged `goal`. `provider`, `model` and `effort` do not count, so you can change the model of a failed task with `configure` and resume. A write task that did not finish is told to inspect the workspace first. A task that failed on a spent quota says when the quota starts anew. Orchestra does not wait or retry by itself, and `run` uses no fallback model. Runs made before `--resume` existed cannot be resumed.

## Tests

```sh
python3 -m tests.run                     # all Python tests
python3 -m tests.run security launcher   # only files whose name contains a word
./orchestra test                         # Rust tests of the /orchestra panel
```

The Python tests need no packages, use fake providers, and run on macOS, Linux, and Windows. They run with a temporary home folder, and a guard fails every test that reaches your settings, a real CLI, another running program, or the internet. `python3 -m tests.run --coverage` also measures line coverage after `pip install -r requirements-dev.txt`. The Rust tests build the patched Codex sources in `.orchestra/native`, which takes a while and needs about 20 GB of free disk space until the next `orchestra build` removes them.

Every push runs the Python tests on Windows and Linux with GitHub Actions (`.github/workflows/tests.yml`). The macOS job starts only by hand (**Actions > Tests > Run workflow**), because GitHub often has no free Mac and then marks the whole run as failed. A push that changes the panel also builds it for Windows and runs its tests there. A failure shows its output on the page of the run.

## License

This project is open source and licensed under the [MIT License](LICENSE).
