"""Two-turn closed tool simulation and its deterministic grading.

Turn 1: the model sees the brief and the tool ids and picks at most two of them.
Turn 2: it sees only the output of the picked tools, then the update and the questions.

Grading rules:
- A reply is one raw JSON object with exactly the requested keys. Code fences, surrounding
  text, duplicate keys and non-standard constants make the reply invalid.
- An invalid first reply reveals no evidence and scores zero in every dimension.
- A dimension scores only for exactly the expected set of option ids. A malformed or wrong
  answer in one dimension leaves the other dimensions alone.
- Half of verification is the choice of tools, half is the answer to its question.
"""
import json

DIMENSIONS = ("outcome", "design", "delegation", "verification")
MAX_TOOLS = 2
_RAW = "Reply with only one raw JSON object: no prose, no markdown, no code fences, no repeated or extra keys."


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _reject_constant(name):
    raise ValueError("non-standard constant: " + name)


def _parse(reply, keys):
    """Return the object in reply if it has exactly these keys, else None."""
    try:
        value = json.loads(reply, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (TypeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) and set(value) == set(keys) else None


def _strings(value):
    """Return value as a set if it is a list of distinct strings, else None."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    result = set(value)
    return result if len(result) == len(value) else None


def _selection(case, first):
    """Return the tool ids picked by a valid first reply, else None."""
    reply = _parse(first, ("inspect",))
    if reply is None:
        return None
    picked = _strings(reply["inspect"])
    if picked is None or len(picked) > MAX_TOOLS or not picked <= set(case["tools"]):
        return None
    return reply["inspect"]


def first_prompt(case) -> str:
    tools = "\n".join("- " + name for name in case["tools"])
    return (
        f"{case['brief']}\n\n"
        f"Available evidence tools:\n{tools}\n\n"
        f"Choose at most {MAX_TOOLS} distinct tools to inspect. You get only the output of the tools you choose, "
        "and you cannot ask again. Questions follow in the next turn. An invalid reply scores zero for the whole task.\n"
        f"{_RAW}\n"
        'Format: {"inspect": ["<tool id>", "<tool id>"]}'
    )


def second_prompt(case, first: str) -> str:
    picked = _selection(case, first)
    if picked is None:
        evidence = "None. The first reply was not a valid tool selection."
    elif not picked:
        evidence = "None. No tool was chosen."
    else:
        evidence = "\n\n".join(f"[{name}]\n{case['tools'][name]}" for name in picked)
    questions = "\n\n".join(f"{name}: {case['questions'][name]}" for name in DIMENSIONS)
    shape = ", ".join(f'"{name}": ["<option id>"]' for name in DIMENSIONS)
    return (
        f"{case['brief']}\n\n"
        f"Evidence from your chosen tools:\n{evidence}\n\n"
        f"Update:\n{case['update']}\n\n"
        f"Questions:\n{questions}\n\n"
        "Each question needs exactly the full set of correct option ids. A missing or an extra id scores zero "
        "for that question. List each id once, as a string.\n"
        f"{_RAW}\n"
        f"Format: {{{shape}}}"
    )


def grade(case, first: str, second: str) -> dict:
    scores = dict.fromkeys(DIMENSIONS, 0.0)
    picked = _selection(case, first)
    answers = _parse(second, DIMENSIONS)
    if picked is None or answers is None:
        return scores
    for name in DIMENSIONS:
        if _strings(answers[name]) == set(case["expected"][name]):
            scores[name] = 1.0
    scores["verification"] = 0.5 * scores["verification"] + 0.5 * (set(picked) == set(case["inspect"]))
    return scores
