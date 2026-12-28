# Hard tasks, second round, 28 December 2026

The [first round](2026-12-26-hard-tasks.md) was too easy for `chief` and `execution`. This one has 15 tasks, nine of them new; `plan`, `log`, `stock`, and `merge` are gone. The Claude aliases stood for Opus 5.6, Sonnet 5.6, and Haiku 5.5. All models worked without tools.

| Role | Tasks |
| --- | --- |
| `chief` | `judge`: check twelve versions of a function and find the smallest input that breaks each wrong one; `crew`: give nine jobs to four agents with quotas and prices; `replan`: plan the rest again after an agent has dropped out |
| `reasoning` | `counting`: four exact counting problems; `houses`: a logic puzzle in which one of thirteen statements is false; `chances`: five problems about games, probabilities, and paths; `network`: seven questions about a road network |
| `execution` | `buffer`: a text buffer with undo that stays fast for texts far too long for the memory; `shop`: a planner for up to 100 jobs, scored by how close it comes to the best known plan |
| `debugging` | `queue` and `calc`: find nine mistakes in each program, of which the report names only three; `rope`: find twelve mistakes without any list |
| `testing` | `limiter`, `share`, and `rangemap`: write tests that accept the right program and reject twenty wrong ones |

First, twelve models did every task of the five roles once. Then five models per role, chosen by score, time, and price, did them until they had three answers for each task.

## Suggested roles

Below every model are its share of passed checks and its average time per task.

| Role | Suggestion | Cheaper | On Gemini | On GPT |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `low`<br>100%, 73 s | `gpt-6.2-sol` `high`<br>100%, 118 s | `gemini-4-neon-medium`<br>100%, 215 s | `gpt-6.2-sol` `high`<br>100%, 118 s |
| `reasoning` | `opus` `low`<br>100%, 40 s | `gpt-6.2-sol` `high`<br>100%, 72 s | `gemini-4-neon-medium`<br>100%, 208 s | `gpt-6.3-astra` `high`<br>100%, 69 s |
| `execution` | `sonnet` `medium`<br>98%, 46 s | `gpt-6.1-terra` `high`<br>92%, 55 s | `gemini-4-carbon-low`<br>97%, 99 s | `gpt-6.3-astra` `medium`<br>99%, 141 s |
| `debugging` | `sonnet` `medium`<br>100%, 48 s | – | `gemini-4-carbon-low`<br>97%, 31 s | `gpt-6.3-astra` `medium`<br>97%, 82 s |
| `testing` | `opus` `medium`<br>97%, 31 s | `sonnet` `medium`<br>95%, 20 s | `gemini-4-neon-medium`<br>98%, 171 s | `gpt-6.3-astra` `medium`<br>96%, 38 s |

- **Among the best models, Claude was the fastest.** Its best model is at most 2 points behind the best one of all in every role, and in `chief` and `reasoning` `opus` `low` solved everything in the shortest time.
- `chief` and `reasoning` still do not separate the strongest models. Five of them solved every task of `reasoning` three times. `judge` was solved by every model except `gpt-6-luna`.
- `gpt-6.3-astra` `medium` is the only model that reached all points in `shop`, in two of three answers. It took three times as long as `sonnet` `medium` for one point more.
- `gemini-4-neon-medium` wrote the best tests, but it needed 171 seconds per task and `opus` `medium` 31 seconds.
- **One answer can mislead.** `gpt-6.1-terra` `high` had 94% in `debugging` after the first pass and 83% after three, because one repaired `rope` failed every check.
- `gemini-4-neon-xhigh` ran into the limit of 15 minutes once, in `share`. That answer counts as 0%.
- There are 6 to 12 answers for each of the five models of a role. Small differences between two models mean nothing.

## Sets

Built from the same answers, with the list prices of the three providers for **Ekonomik**:

| Role | Kalite | Token | Ekonomik | Optimize |
| --- | --- | --- | --- | --- |
| `chief` | `opus` `low` | `gpt-6.3-astra` `high` | `gpt-6.2-sol` `high` | `opus` `low` |
| `reasoning` | `opus` `low` | `gpt-6.3-astra` `high` | `gpt-6.2-sol` `high` | `opus` `low` |
| `execution` | `gpt-6.3-astra` `medium` | `gpt-6.1-terra` `high` | `gpt-6.1-terra` `high` | `sonnet` `medium` |
| `debugging` | `opus` `low` | `gemini-4-carbon-low` | `sonnet` `medium` | `gemini-4-carbon-low` |
| `testing` | `gemini-4-neon-medium` | `gpt-6.3-astra` `medium` | `sonnet` `medium` | `sonnet` `medium` |

## How it was measured

- Tests with more than 70 lines lose points in proportion. In the first round they counted as 0%, so its `testing` scores are lower than the ones for the same answers here.
- `shop` and `buffer` also measure how fast the program is. All answers were therefore graded again at the end, while no model was asked.
- The computer went to sleep during one answer of `gemini-4-carbon-low` to `rangemap`. Its time was useless, so the question was asked again. The first answer had 76%, the one that counts has 27%.
- A dash means that a model did not get this task. Its other answers come from the first round or from a trial of the new tasks (`gpt-6-luna`), and its average cannot be compared with the full rows.

## Results per task

### `chief`

| Model | `crew` | `judge` | `replan` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `low` | 100% | 100% | 100% | 100% | 73 s | 7782 | 9 |
| `opus` `medium` | 100% | 100% | 100% | 100% | 78 s | 8381 | 9 |
| `opus` `xhigh` | 100% | 100% | 100% | 100% | 105 s | 12121 | 3 |
| `gpt-6.2-sol` `high` | 100% | 100% | 100% | 100% | 118 s | 5668 | 9 |
| `gemini-4-neon-medium` | 100% | 100% | 100% | 100% | 215 s | 33719 | 9 |
| `gemini-4-neon-xhigh` | 100% | 100% | 100% | 100% | 434 s | 68344 | 3 |
| `gemini-4-carbon-low` | 100% | 100% | 100% | 100% | 548 s | 63484 | 3 |
| `gpt-6.3-astra` `high` | 93% | 100% | 100% | 98% | 80 s | 2808 | 9 |
| `sonnet` `medium` | 80% | 100% | 100% | 93% | 99 s | 13145 | 3 |
| `gpt-6.3-astra` `medium` | 80% | 100% | 83% | 88% | 74 s | 1801 | 3 |
| `gpt-6.1-terra` `high` | 80% | 100% | 50% | 77% | 100 s | 4539 | 3 |
| `haiku` `low` | 40% | 100% | 83% | 74% | 470 s | 104554 | 3 |
| `gpt-6-luna` `low` | – | 17% | – | 17% | 8 s | 248 | 1 |

### `reasoning`

| Model | `houses` | `counting` | `chances` | `network` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `low` | 100% | 100% | 100% | 100% | 100% | 40 s | 4661 | 12 |
| `opus` `medium` | 100% | 100% | 100% | 100% | 100% | 41 s | 4749 | 12 |
| `sonnet` `high` | 100% | 100% | – | – | 100% | 46 s | 7434 | 4 |
| `opus` `xhigh` | 100% | 100% | 100% | 100% | 100% | 61 s | 7683 | 4 |
| `gpt-6.3-astra` `high` | 100% | 100% | 100% | 100% | 100% | 69 s | 2473 | 12 |
| `gpt-6.2-sol` `high` | 100% | 100% | 100% | 100% | 100% | 72 s | 3429 | 12 |
| `gemini-4-neon-medium` | 100% | 100% | 100% | 100% | 100% | 208 s | 34702 | 12 |
| `gemini-4-neon-xhigh` | 100% | 100% | 100% | 100% | 100% | 443 s | 75430 | 4 |
| `gemini-4-carbon-low` | 100% | 88% | 100% | 100% | 96% | 292 s | 34125 | 6 |
| `sonnet` `low` | 100% | 88% | – | – | 94% | 29 s | 3869 | 4 |
| `sonnet` `medium` | 100% | 75% | 100% | 100% | 94% | 73 s | 7145 | 4 |
| `gpt-6.3-astra` `medium` | 100% | 75% | 80% | 100% | 89% | 66 s | 1845 | 4 |
| `haiku` `low` | 100% | 75% | 80% | 100% | 89% | 325 s | 56272 | 4 |
| `gemini-helium-low` | 100% | 75% | – | – | 88% | 25 s | 6439 | 4 |
| `gpt-6-sol` `low` | 100% | 75% | – | – | 88% | 64 s | 3378 | 4 |
| `gemini-4-hydrogen-low` | 100% | 62% | – | – | 81% | 74 s | 16886 | 4 |
| `gpt-5.6-luna` `high` | 100% | 62% | – | – | 81% | 332 s | 18282 | 4 |
| `gpt-6.1-terra` `high` | 100% | 75% | 0% | 100% | 69% | 41 s | 1771 | 4 |
| `gpt-6.1-terra` `low` | 0% | 25% | – | – | 12% | 24 s | 521 | 4 |
| `gpt-6-luna` `low` | – | – | – | 0% | 0% | 5 s | 53 | 1 |

### `execution`

| Model | `shop` | `buffer` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gpt-6.3-astra` `medium` | 99% | 100% | 99% | 141 s | 6091 | 6 |
| `sonnet` `medium` | 96% | 100% | 98% | 46 s | 7225 | 6 |
| `opus` `low` | 96% | 100% | 98% | 104 s | 12228 | 2 |
| `opus` `xhigh` | 96% | 100% | 98% | 257 s | 30087 | 2 |
| `gpt-6.2-sol` `high` | 96% | 100% | 98% | 281 s | 13788 | 2 |
| `gpt-6.3-astra` `high` | 96% | 100% | 98% | 347 s | 12891 | 2 |
| `gemini-4-neon-xhigh` | 96% | 100% | 98% | 671 s | 103770 | 2 |
| `opus` `medium` | 94% | 100% | 97% | 98 s | 11572 | 6 |
| `gemini-4-carbon-low` | 93% | 100% | 97% | 99 s | 10978 | 6 |
| `gemini-4-neon-medium` | 92% | 100% | 96% | 210 s | 32702 | 2 |
| `gpt-6.1-terra` `high` | 85% | 100% | 92% | 55 s | 2858 | 6 |
| `haiku` `low` | 88% | 85% | 86% | 61 s | 13804 | 2 |

### `debugging`

| Model | `queue` | `calc` | `rope` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `opus` `low` | 100% | 100% | 100% | 100% | 47 s | 5853 | 9 |
| `sonnet` `medium` | 100% | 100% | 100% | 100% | 48 s | 7191 | 9 |
| `opus` `medium` | 100% | 100% | 100% | 100% | 49 s | 6036 | 5 |
| `gemini-4-neon-xhigh` | 100% | 100% | 100% | 100% | 497 s | 77968 | 3 |
| `gemini-4-carbon-low` | 100% | 92% | 100% | 97% | 31 s | 3164 | 9 |
| `gpt-6.3-astra` `medium` | 100% | 92% | 100% | 97% | 82 s | 3821 | 9 |
| `opus` `xhigh` | 100% | 91% | 100% | 96% | 86 s | 10514 | 5 |
| `gpt-6.3-astra` `high` | 100% | 88% | 100% | 96% | 185 s | 8261 | 3 |
| `gpt-6.2-sol` `high` | 100% | 88% | 100% | 96% | 369 s | 6059 | 3 |
| `gpt-6.2-sol` `low` | 100% | 88% | – | 94% | 49 s | 2280 | 4 |
| `gemini-4-neon-medium` | 100% | 82% | 100% | 94% | 131 s | 21066 | 3 |
| `gemini-helium-low` | 100% | 85% | – | 93% | 25 s | 6520 | 4 |
| `gpt-6.2-sol` `medium` | 100% | 85% | – | 93% | 78 s | 3621 | 4 |
| `gpt-6-sol` `low` | 100% | 82% | – | 91% | 47 s | 2425 | 4 |
| `gemini-4-hydrogen-low` | 88% | 82% | – | 85% | 22 s | 5582 | 4 |
| `haiku` `low` | 77% | 76% | 100% | 84% | 88 s | 20859 | 3 |
| `gpt-6.1-terra` `high` | 100% | 82% | 67% | 83% | 46 s | 2331 | 9 |
| `gpt-5.6-luna` `low` | 81% | 74% | – | 77% | 47 s | 2455 | 4 |
| `gpt-6-luna` `low` | – | – | 0% | 0% | 5 s | 68 | 1 |

### `testing`

| Model | `limiter` | `share` | `rangemap` | Average | Time | Output tokens | Answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemini-4-neon-medium` | 97% | 100% | 98% | 98% | 171 s | 28376 | 9 |
| `gemini-helium-medium` | 96% | 100% | – | 98% | 60 s | 15728 | 4 |
| `opus` `medium` | 97% | 98% | 96% | 97% | 31 s | 3527 | 9 |
| `gpt-6.3-astra` `medium` | 98% | 100% | 90% | 96% | 38 s | 1562 | 9 |
| `gpt-6.3-astra` `high` | 100% | 95% | 90% | 95% | 313 s | 4920 | 3 |
| `sonnet` `medium` | 85% | 100% | 100% | 95% | 20 s | 2768 | 9 |
| `gpt-6.2-sol` `medium` | 81% | 100% | – | 91% | 41 s | 1839 | 4 |
| `opus` `xhigh` | 81% | 91% | 99% | 90% | 88 s | 10311 | 3 |
| `gpt-6.2-sol` `high` | 100% | 100% | 67% | 89% | 175 s | 5213 | 9 |
| `opus` `low` | 89% | 95% | 82% | 89% | 26 s | 2999 | 3 |
| `gemini-helium-low` | 90% | 86% | – | 88% | 20 s | 4868 | 4 |
| `sonnet` `low` | 71% | 98% | – | 84% | 20 s | 2685 | 4 |
| `gpt-6.1-terra` `high` | 82% | 90% | 74% | 82% | 26 s | 1174 | 3 |
| `haiku` `low` | 79% | 81% | 71% | 78% | 56 s | 13498 | 5 |
| `gemini-4-neon-xhigh` | 100% | 0% | 100% | 67% | 813 s | 124652 | 3 |
| `gemini-4-carbon-low` | 81% | 36% | 27% | 52% | 17 s | 1485 | 5 |
| `gpt-5.6-luna` `low` | 51% | 48% | – | 50% | 31 s | 1575 | 4 |
| `gpt-6-luna` `low` | 60% | 19% | – | 39% | 15 s | 673 | 4 |
| `gpt-6-luna` `medium` | 56% | 21% | – | 39% | 15 s | 684 | 4 |
