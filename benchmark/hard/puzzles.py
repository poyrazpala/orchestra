"""Problems with one exact answer. The tests work out every answer again from the data below."""

# ---- plan: three agents, ten jobs

JOBS = {  # id: (minutes, kind, needs)
    "A": (3, "code", ""),
    "B": (5, "code", ""),
    "C": (4, "research", ""),
    "D": (6, "code", "AC"),
    "E": (2, "test", "A"),
    "F": (4, "test", "BD"),
    "G": (3, "research", "C"),
    "H": (5, "code", "BG"),
    "I": (3, "test", "H"),
    "J": (2, "review", "DH"),
}
AGENTS = {"Kim": {"code", "review"}, "Lee": {"code", "test"}, "Max": {"research", "test", "review"}}
PLAN_TEXT = """You lead three agents. An agent works on one job at a time and finishes it without a break. A job can start as soon as all jobs that it needs are finished and an agent who can do its kind is free. Agents may also wait on purpose.

Agents: Kim can do code and review. Lee can do code and test. Max can do research, test and review.

Jobs (minutes, kind, needs):
A: 3, code, needs nothing
B: 5, code, needs nothing
C: 4, research, needs nothing
D: 6, code, needs A and C
E: 2, test, needs A
F: 4, test, needs B and D
G: 3, research, needs C
H: 5, code, needs B and G
I: 3, test, needs H
J: 2, review, needs D and H. The agent who did D must not do J.

Everything starts at minute 0. Answer these questions, each one on its own, with the smallest possible number of minutes:

- `finish`: when can all ten jobs be finished at the earliest?
- `finish_late_lee`: the same if Lee can only start to work at minute 6?
- `finish_same_hands`: the same as the first question, but F and I must be done by the same agent, and that agent must be Max?
- `finish_redo`: the same as the first question, but B turns out to be useless when it is finished: directly after B, the same agent must do B a second time, another 5 minutes, and only then B counts as finished?
"""

PLAN_ANSWER = {"finish": 15, "finish_late_lee": 16, "finish_same_hands": 17, "finish_redo": 18}

# ---- log: the state of eight work items

ITEMS = {  # id: (files, needs)
    "W1": ("auth.py", ""),
    "W2": ("db.py cache.py", ""),
    "W3": ("api.py", "W1 W2"),
    "W4": ("ui.js", "W3"),
    "W5": ("cache.py", "W2"),
    "W6": ("docs.md", ""),
    "W7": ("api.py ui.js", "W3"),
    "W8": ("jobs.py db.py", "W2"),
}
LOG = [
    ("commit", "c1", "W1", "Ada", "auth.py"),
    ("commit", "c2", "W2", "Ben", "db.py cache.py"),
    ("test", "W1", True),
    ("review", "W1", "Ada", True),
    ("test", "W2", True),
    ("review", "W2", "Cem", True),
    ("commit", "c3", "W3", "Ada", "api.py"),
    ("review", "W1", "Ben", True),
    ("test", "W3", False),
    ("commit", "c4", "W5", "Cem", "cache.py"),
    ("test", "W5", True),
    ("commit", "c5", "W3", "Ada", "api.py auth.py"),
    ("test", "W3", True),
    ("review", "W3", "Cem", True),
    ("review", "W5", "Ada", True),
    ("commit", "c6", "W6", "Ben", "docs.md"),
    ("test", "W1", True),
    ("commit", "c7", "W4", "Cem", "ui.js"),
    ("test", "W4", True),
    ("review", "W4", "Ben", False),
    ("test", "W2", True),
    ("commit", "c8", "W8", "Ben", "jobs.py db.py"),
    ("test", "W8", True),
    ("review", "W8", "Ada", True),
    ("revert", "c4"),
    ("review", "W6", "Cem", True),
    ("commit", "c9", "W4", "Ada", "ui.js"),
    ("review", "W4", "Cem", True),
    ("test", "W4", True),
    ("review", "W2", "Ada", True),
    ("commit", "c10", "W7", "Cem", "api.py ui.js"),
    ("review", "W1", "Cem", True),
    ("test", "W7", True),
    ("revert", "c8"),
    ("review", "W7", "Ada", True),
    ("test", "W2", True),
    ("review", "W3", "Ben", True),
    ("review", "W6", "Ada", True),
    ("test", "W8", True),
]
LOG_RULES = """You lead a team and judge the state of eight work items from the log below, by these rules only:

1. A commit belongs to one item, has one author, and changes files. A revert undoes one commit: it changes all files of that commit again, and the commit no longer counts as a commit of its item.
2. An item has work if at least one of its commits counts.
3. A test or review entry is about the state of the item's own files (see the list of items) at that moment. As soon as a later commit or revert, of any item, changes one of these files, the entry is out of date and does not count any more.
4. A review by a person who is the author of a counting commit of this item does not count. This is judged at the end of the log, not at the moment of the review.
5. Of the entries of an item that count, only the last test and the last review matter.
6. The status of an item is the first of these that fits:
   - "empty": the item has no work.
   - "broken": its last counting test failed, or its last counting review was a rejection.
   - "untested": it has no counting test.
   - "unreviewed": it has no counting review.
   - "blocked": an item that it needs, directly or through other items, does not have the status "done" or "blocked".
   - "done": none of the above.
"""


def log_text():
    lines = []
    for n, e in enumerate(LOG, 1):
        lines.append(
            f"{n:2}. "
            + {
                "commit": lambda: f"commit {e[1]} for {e[2]} by {e[3]}, changes {e[4].replace(' ', ', ')}",
                "test": lambda: f"test of {e[1]}: {'passed' if e[2] else 'failed'}",
                "review": lambda: f"review of {e[1]} by {e[2]}: {'approved' if e[3] else 'rejected'}",
                "revert": lambda: f"revert of {e[1]}",
            }[e[0]]()
        )
    return "\n".join(lines)


LOG_ANSWER = {
    "W1": "done",
    "W2": "unreviewed",
    "W3": "untested",
    "W4": "untested",
    "W5": "empty",
    "W6": "untested",
    "W7": "blocked",
    "W8": "empty",
}

# ---- counting

COUNT_TEXT = """Answer four separate questions. Every answer is exact.

- `orders`: In how many orders can the numbers 1 to 7 stand in a row if no two neighbours differ by exactly 1 and no number k stands at position k?
- `grids`: How many ways are there to fill a 4 by 4 grid with 0 and 1 so that every row and every column has exactly two 1s and no 2 by 2 block of neighbouring cells consists of four equal digits?
- `numbers`: How many whole numbers from 1 to 99999 have the digit sum 20, are divisible by 11, and do not contain the digit 0?
- `draws`: A bag holds 3 red, 3 blue and 2 green balls. Balls are drawn one after the other without putting them back until every colour has been drawn at least once. What is the expected number of draws? Give a reduced fraction as text, such as "7/3".
"""
COUNT_ANSWER = {"orders": 214, "grids": 82, "numbers": 405, "draws": "59/14"}

# ---- houses: thirteen clues, one of them is false

NAMES = ("Ela", "Finn", "Gus", "Hana", "Ivo")
PETS = ("cat", "dog", "fish", "owl", "pony")
DRINKS = ("cola", "juice", "milk", "tea", "water")
CLUES = [  # text, kind, and what it is about
    ("The person with the cat lives directly next to Hana.", "next", "cat", "Hana"),
    ("Finn has the owl, or Finn drinks water, but not both.", "either", "Finn", "owl", "water"),
    ("Exactly two houses are between Gus and the person with the cat.", "two between", "Gus", "cat"),
    ("The person with the dog lives somewhere to the left of the person who drinks cola.", "left", "dog", "cola"),
    (
        "Exactly two houses are between the person who drinks juice and the person with the cat.",
        "two between",
        "juice",
        "cat",
    ),
    ("The person who drinks milk lives somewhere to the left of Finn.", "left", "milk", "Finn"),
    ("Finn does not drink water and does not live next to the person who does.", "apart", "Finn", "water"),
    (
        "Exactly two houses are between the person who drinks tea and the person with the owl.",
        "two between",
        "tea",
        "owl",
    ),
    ("Hana does not drink tea and does not live next to the person who does.", "apart", "Hana", "tea"),
    (
        "The house numbers of the person who drinks milk and the person with the owl are both odd or both even.",
        "same parity",
        "milk",
        "owl",
    ),
    ("Exactly two houses are between Ela and the person who drinks juice.", "two between", "Ela", "juice"),
    (
        "Exactly two houses are between the person who drinks water and the person with the pony.",
        "two between",
        "water",
        "pony",
    ),
    ("The person with the fish lives somewhere to the left of Hana.", "left", "fish", "Hana"),
]
HOUSES_ANSWER = {
    "false_statement": 10,
    "people": ["Ivo", "Ela", "Hana", "Finn", "Gus"],
    "pets": ["fish", "cat", "dog", "owl", "pony"],
    "drinks": ["tea", "water", "milk", "cola", "juice"],
}


def houses_text() -> str:
    clues = "\n".join(f"{number}. {clue[0]}" for number, clue in enumerate(CLUES, 1))
    return f"""Five houses stand in a row, numbered 1 to 5 from left to right. In each house lives one person with one pet and one drink. All of them are different.

People: {', '.join(NAMES)}. Pets: {', '.join(PETS)}. Drinks: {', '.join(DRINKS)}.

Exactly one of these {len(CLUES)} statements is false, all others are true:

{clues}

Find the number of the false statement and who lives where. There is exactly one solution. Give people, pets and drinks as lists in the order of the houses 1 to 5."""


def items_text() -> str:
    rows = []
    for item, (files, needs) in ITEMS.items():
        rows.append(f"{item}: files {files.replace(' ', ', ')}; needs {needs.replace(' ', ' and ') or 'nothing'}")
    return "\n".join(rows)


# id -> text, form of the answer, right answer
PUZZLES = {
    "plan": (PLAN_TEXT, '{"finish": 0, "finish_late_lee": 0, "finish_same_hands": 0, "finish_redo": 0}', PLAN_ANSWER),
    "log": (
        f"{LOG_RULES}\nItems:\n{items_text()}\n\nLog:\n{log_text()}",
        '{"W1": "status", "W2": "status", "W3": "status", "W4": "status", "W5": "status", "W6": "status", "W7": "status", "W8": "status"}',
        LOG_ANSWER,
    ),
    "counting": (COUNT_TEXT, '{"orders": 0, "grids": 0, "numbers": 0, "draws": "0/1"}', COUNT_ANSWER),
    "houses": (
        houses_text(),
        '{"false_statement": 0, "people": ["", "", "", "", ""], "pets": ["", "", "", "", ""], "drinks": ["", "", "", "", ""]}',
        HOUSES_ANSWER,
    ),
}
