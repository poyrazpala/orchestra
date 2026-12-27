# Hard tasks, 26 December 2026

Three finalists per role and provider of the [easy questions](2026-12-26-easy-questions.md) did two hard tasks of their role, each task twice, without tools. The Claude aliases stood for Opus 5.6, Sonnet 5.6, and Haiku 5.5.

| Role | Tasks |
| --- | --- |
| `chief` | `plan`: shortest schedule for three agents and ten jobs; `log`: the state of eight work items from a log of commits, tests, reviews and reverts |
| `reasoning` | `counting`: four exact counting problems; `houses`: a logic puzzle in which one of thirteen statements is false |
| `execution` | `stock`: rework a small program to support expiry dates, reservations and returns; `merge`: a three-way merge of JSON documents |
| `debugging` | `queue` and `calc`: find nine mistakes in each program, of which the report names only three |
| `testing` | `limiter` and `share`: write tests that accept the right program and reject twenty wrong ones |

Nearly every model solved the tasks of `chief` and `execution`, so this round says little about these two roles.

## Suggested roles

Below every model are its share of passed checks and its average time per task.

| Role | Suggestion | Cheaper | On Gemini | On GPT |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `xhigh`<br>100%, 14 s | `opus` `low`<br>100%, 11 s | `gemini-4-hydrogen-low`<br>100%, 15 s | `gpt-6.1-terra` `low`<br>100%, 17 s |
| `reasoning` | `opus` `medium`<br>100%, 31 s | `sonnet` `low`<br>94%, 29 s | `gemini-helium-low`<br>88%, 25 s | `gpt-6-sol` `low`<br>88%, 64 s |
| `execution` | `sonnet` `medium`<br>100%, 24 s | – | `gemini-4-carbon-low`<br>100%, 22 s | `gpt-6.3-astra` `medium`<br>100%, 33 s |
| `debugging` | `opus` `medium`<br>100%, 49 s | `sonnet` `medium`<br>100%, 49 s | `gemini-4-carbon-low`<br>97%, 37 s | `gpt-6.2-sol` `low`<br>94%, 49 s |
| `testing` | `opus` `medium`<br>96%, 37 s | – | `gemini-helium-low`<br>88%, 20 s | `gpt-6.3-astra` `medium`<br>75%, 34 s |

- `opus` `medium` passed every check in reasoning and debugging and was the best in testing. For the `chief`, `opus` `low` was just as correct and a little faster; `xhigh` is the suggestion because the Chief also judges the work of the others, which no task here measures.
- `gemini-4-carbon-low` was the most accurate Gemini model in reasoning too (94%), but it took 193 seconds per task.
- The GPT finalists for `execution` and `testing` were light Luna models, because the matrix picks by speed and tokens once the answers are correct. So `gpt-6.3-astra` and `gpt-6.2-sol` with `medium` did the hard tasks of `execution`, `debugging`, and `testing` as well. Both solved the execution tasks every time.
- **`testing` is the weakest role of GPT.** `gpt-6.3-astra` found every mistake in three of its four answers. The fourth broke the limit of 70 lines and counts as 0%, and so did two answers of `gpt-6.2-sol`.
- Four answers per row are few. Small differences between two models mean nothing.

## Sets

Built on 27 December from the same answers, with the list prices of the three providers for **Ekonomik**:

| Role | Kalite | Token | Ekonomik | Optimize |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `low` | `gpt-6.1-terra` `low` | `haiku` `low` | `opus` `low` |
| `reasoning` | `opus` `medium` | `opus` `medium` | `sonnet` `low` | `opus` `medium` |
| `execution` | `gemini-helium-low` | `gpt-6.3-astra` `medium` | `gpt-6.2-sol` `medium` | `gemini-helium-low` |
| `debugging` | `sonnet` `medium` | `gpt-6.2-sol` `low` | `gpt-6.2-sol` `low` | `gemini-4-carbon-low` |
| `testing` | `opus` `medium` | `opus` `medium` | `opus` `medium` | `opus` `medium` |

## Results per task

### `chief`

| Model | `plan` | `log` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `low` | 100% | 100% | 100% | 11 s | 1152 | 4 |
| `opus` `xhigh` | 100% | 100% | 100% | 14 s | 1664 | 4 |
| `gemini-4-hydrogen-low` | 100% | 100% | 100% | 15 s | 3185 | 4 |
| `gpt-6.1-terra` `low` | 100% | 100% | 100% | 17 s | 434 | 4 |
| `gemini-4-hydrogen-medium` | 100% | 100% | 100% | 25 s | 6101 | 4 |
| `haiku` `low` | 100% | 100% | 100% | 26 s | 5287 | 4 |
| `gemini-4-carbon-low` | 100% | 100% | 100% | 34 s | 3455 | 4 |
| `gpt-6-sol` `low` | 88% | 100% | 94% | 14 s | 591 | 4 |
| `gpt-5.6-luna` `low` | 50% | 94% | 72% | 22 s | 1069 | 4 |

### `reasoning`

| Model | `houses` | `counting` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `medium` | 100% | 100% | 100% | 31 s | 3612 | 4 |
| `sonnet` `high` | 100% | 100% | 100% | 46 s | 7434 | 4 |
| `sonnet` `low` | 100% | 88% | 94% | 29 s | 3869 | 4 |
| `gemini-4-carbon-low` | 100% | 88% | 94% | 193 s | 22447 | 4 |
| `gemini-helium-low` | 100% | 75% | 88% | 25 s | 6439 | 4 |
| `gpt-6-sol` `low` | 100% | 75% | 88% | 64 s | 3378 | 4 |
| `gemini-4-hydrogen-low` | 100% | 62% | 81% | 74 s | 16886 | 4 |
| `gpt-5.6-luna` `high` | 100% | 62% | 81% | 332 s | 18282 | 4 |
| `gpt-6.1-terra` `low` | 0% | 25% | 12% | 24 s | 521 | 4 |

### `execution`

| Model | `stock` | `merge` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemini-helium-low` | 100% | 100% | 100% | 14 s | 3314 | 4 |
| `gemini-4-hydrogen-low` | 100% | 100% | 100% | 18 s | 3944 | 4 |
| `gemini-4-carbon-low` | 100% | 100% | 100% | 22 s | 2170 | 4 |
| `sonnet` `medium` | 100% | 100% | 100% | 24 s | 3583 | 4 |
| `opus` `low` | 100% | 100% | 100% | 26 s | 3185 | 4 |
| `gpt-6.3-astra` `medium` | 100% | 100% | 100% | 33 s | 1258 | 4 |
| `gpt-6.2-sol` `medium` | 100% | 100% | 100% | 40 s | 1550 | 4 |
| `haiku` `medium` | 100% | 100% | 100% | 54 s | 13406 | 4 |
| `gpt-5.6-luna` `max` | 100% | 100% | 100% | 298 s | 16406 | 4 |
| `gpt-6-luna` `low` | 90% | 78% | 84% | 28 s | 1366 | 4 |
| `gpt-6-luna` `medium` | 75% | 80% | 78% | 29 s | 1443 | 4 |

### `debugging`

| Model | `queue` | `calc` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `sonnet` `medium` | 100% | 100% | 100% | 49 s | 7005 | 4 |
| `opus` `medium` | 100% | 100% | 100% | 49 s | 6062 | 4 |
| `gemini-4-carbon-low` | 100% | 94% | 97% | 37 s | 3544 | 4 |
| `gpt-6.3-astra` `medium` | 100% | 94% | 97% | 73 s | 3330 | 4 |
| `opus` `xhigh` | 100% | 91% | 96% | 91 s | 11062 | 4 |
| `gpt-6.2-sol` `low` | 100% | 88% | 94% | 49 s | 2280 | 4 |
| `gemini-helium-low` | 100% | 85% | 93% | 25 s | 6520 | 4 |
| `gpt-6.2-sol` `medium` | 100% | 85% | 93% | 78 s | 3621 | 4 |
| `gpt-6-sol` `low` | 100% | 82% | 91% | 47 s | 2425 | 4 |
| `gemini-4-hydrogen-low` | 88% | 82% | 85% | 22 s | 5582 | 4 |
| `gpt-5.6-luna` `low` | 81% | 74% | 77% | 47 s | 2455 | 4 |

### `testing`

| Model | `limiter` | `share` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `medium` | 95% | 98% | 96% | 37 s | 4072 | 4 |
| `gemini-helium-low` | 90% | 86% | 88% | 20 s | 4868 | 4 |
| `haiku` `low` | 79% | 81% | 80% | 51 s | 12073 | 4 |
| `gpt-6.3-astra` `medium` | 50% | 100% | 75% | 34 s | 1264 | 4 |
| `gemini-helium-medium` | 48% | 100% | 74% | 60 s | 15728 | 4 |
| `gemini-4-carbon-low` | 81% | 36% | 58% | 16 s | 1464 | 4 |
| `gpt-6.2-sol` `medium` | 0% | 100% | 50% | 41 s | 1839 | 4 |
| `gpt-6-luna` `low` | 60% | 19% | 39% | 15 s | 673 | 4 |
| `sonnet` `low` | 0% | 50% | 25% | 20 s | 2685 | 4 |
| `gpt-6-luna` `medium` | 26% | 21% | 24% | 15 s | 684 | 4 |
| `gpt-5.6-luna` `low` | 0% | 48% | 24% | 31 s | 1575 | 4 |

## Score sheets

The score is 60% correct answers, 20% time, and 20% output tokens. The hard tasks count for 70% of each part and the easy questions of the matrix for 30%, which are 15 per role for a finalist and three for the two added GPT models. Time and tokens are measured against the best model of the same role and provider, so **do not compare scores between the providers**. The calls to Codex and Antigravity still carried the global instructions of the computer they ran on, those to Claude did not.

Codex had a shell when it answered the easy questions for the first time, unlike the other two. The seven rows of the GPT sheet with answers of more than one step were therefore asked again without tools, and every answer was correct again. The answers came more slowly that time, which cost some of these rows up to three points. In the answers that were looked at, the extra step was no command but a failed attempt to start a subagent. The finalists were chosen from the first answers.

### Claude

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

### Gemini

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

### GPT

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
