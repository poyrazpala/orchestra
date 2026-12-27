# Easy questions, 26 December 2026

Every Claude and Gemini model answered the same 30 easy questions, six for each of the five roles. These two tables compare speed and token use: time and output tokens have the same weight, 100 is the best possible value within one table, and a candidate with a wrong or missing answer gets no score. All 53 combinations of GPT model and effort answered their 15 screening questions correctly, with a shell at hand. Claude Fable is missing because it needed paid usage credits on the plan in use.

The best three models per role and provider went on to the [hard tasks](2026-12-26-hard-tasks.md).

## Claude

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

## Gemini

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
