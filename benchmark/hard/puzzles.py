"""Problems with one exact answer. The tests work out every answer again from the data below."""

import json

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


# ---- crew: nine jobs, four agents, points and quotas

CREW = {  # id: ({agent: (minutes, points)}, needs)
    "A": ({"Ben": (3, 5), "Cem": (3, 3), "Dua": (4, 2)}, ""),
    "B": ({"Ben": (3, 4), "Cem": (3, 3), "Dua": (5, 1)}, "A"),
    "C": ({"Ada": (2, 7), "Cem": (3, 3)}, ""),
    "D": ({"Ada": (5, 15), "Cem": (9, 7), "Dua": (11, 3)}, "BC"),
    "E": ({"Ben": (4, 7), "Cem": (5, 3), "Dua": (6, 2)}, ""),
    "F": ({"Ada": (6, 19), "Ben": (8, 13), "Cem": (10, 8)}, "E"),
    "G": ({"Ada": (3, 10), "Cem": (5, 5), "Dua": (6, 3)}, "EF"),
    "H": ({"Ben": (6, 8), "Cem": (7, 5), "Dua": (9, 2)}, "DE"),
    "I": ({"Ben": (2, 3), "Cem": (3, 2), "Dua": (5, 1)}, "E"),
}
QUOTAS = {"Ada": 21, "Ben": 17, "Cem": 14, "Dua": 7}


def options_text(agents) -> str:
    return ", ".join(f"{agent} {minutes} min / {points} p" for agent, (minutes, points) in agents.items())


def crew_text() -> str:
    jobs = "\n".join(
        f"{job}: needs {' and '.join(needs) or 'nothing'}. "
        + options_text(agents)
        for job, (agents, needs) in CREW.items()
    )
    return f"""You lead four agents and give out nine jobs. Every job is done once, by one agent, without a break. An agent works on one job at a time. The list shows who can do a job, how many minutes the agent takes for it, and how many points it costs.

{jobs}

Rules:

- Quotas: {', '.join(f'{agent} can spend at most {points} points' for agent, points in QUOTAS.items())} in total.
- A job can start when all jobs that it needs are finished. If a needed job was done by another agent, there is a handover: the job can start 1 minute after that needed job is finished at the earliest. An agent can do other work during a handover.
- G and I must be done by two different agents.
- Agents may wait on purpose. Everything starts at minute 0.

Answer these questions, each one on its own:

- `fewest_points`: the smallest number of points for all nine jobs, however long it takes?
- `earliest`: the earliest minute at which all nine jobs can be finished?
- `earliest_45`: the same if all jobs together may cost at most 45 points?
- `points_by_26`: the smallest number of points if all jobs must be finished by minute 26?
- `earliest_without_ben`: the earliest minute at which all nine jobs can be finished if Ben is not there?
"""


CREW_ANSWER = {"fewest_points": 34, "earliest": 22, "earliest_45": 25, "points_by_26": 42, "earliest_without_ben": 34}

# ---- replan: the same rules in the middle of the work

NOW = 12
REPLAN = {  # id: ({agent: (minutes, points)}, needs)
    "C": ({"Ada": (3, 6), "Eda": (2, 4)}, "AB"),
    "D": ({"Ada": (3, 10), "Cem": (4, 4), "Eda": (4, 7)}, "B"),
    "E": ({"Ada": (3, 9), "Cem": (4, 4)}, "B"),
    "F": ({"Ada": (5, 16), "Cem": (8, 6), "Eda": (6, 12)}, "A"),
    "G": ({"Ada": (1, 6), "Dua": (5, 2), "Eda": (3, 4)}, "BF"),
    "H": ({"Cem": (10, 8), "Dua": (14, 4), "Eda": (7, 14)}, "FG"),
    "K": ({"Ada": (4, 13), "Cem": (7, 5), "Dua": (8, 3)}, "GH"),
    "L": ({"Ada": (3, 9), "Cem": (5, 4)}, "H"),
    "M": ({"Dua": (7, 2), "Eda": (4, 6)}, "F"),
    "N": ({"Ada": (5, 14), "Cem": (6, 5), "Eda": (5, 10)}, "GH"),
}
OVER = {"A": ("Ada", 9), "B": ("Cem", 9)}  # id: (agent, end)
RUNNING = {"C": ("Ada", 14), "D": ("Cem", 15)}
LEFT = {'Ada': 21, 'Cem': 15, 'Dua': 7, 'Eda': 18}


def replan_text() -> str:
    jobs = "\n".join(
        f"{job}: needs {' and '.join(needs)}. {options_text(agents)}" for job, (agents, needs) in REPLAN.items()
    )
    return f"""You lead a team of agents. It is minute {NOW}. Ben has just spent the quota and is gone, so you have to plan the rest of the work again with Ada, Cem, Dua and Eda.

Finished: A by Ada at minute 9, B by Cem at minute 9.
Running since minute 11: C by Ada, finished at minute 14; D by Cem, finished at minute 15. Their points are paid already.
Open: E, F, G, H, K, L, M and N. Nothing of them is done.

The list shows for every job what it needs, who can do it, how many minutes the agent takes for it, and how many points it costs.

{jobs}

Rules:

- An open job is done once, by one agent, without a break. An agent works on one job at a time.
- A job can start when all jobs that it needs are finished, but not before minute {NOW}. If a needed job was done by another agent, there is a handover: the job can start 1 minute after that needed job is finished at the earliest. An agent can do other work during a handover.
- Points that are left: {', '.join(f'{agent} {points}' for agent, points in LEFT.items())}. No agent can spend more than that.
- Agents may wait on purpose.

Answer these questions, each one on its own. Points are always the points for everything that is started from now on.

- `earliest`: the earliest minute at which all jobs can be finished?
- `fewest_points`: the smallest number of points for the rest of the work, however long it takes?
- `earliest_45`: the earliest minute at which all jobs can be finished with at most 45 points?
- `points_by_44`: the smallest number of points if all jobs must be finished by minute 44?
- `earliest_eda_late`: the earliest minute at which all jobs can be finished if Eda can only start to work at minute 18?
- `earliest_stop`: the earliest minute at which all jobs can be finished if you may also stop D now? Then Cem is free at once, the points for D are lost, and D is an open job that somebody has to do from the beginning and pay again.
"""


REPLAN_ANSWER = {
    "earliest": 41, "fewest_points": 41, "earliest_45": 46, "points_by_44": 47, "earliest_eda_late": 42, "earliest_stop": 40
}

# ---- chances

CHANCES_TEXT = """Answer five separate questions. Every answer is exact. Give fractions reduced and as text, such as "7/3".

- `stones`: Two players take turns to take 1 to 5 stones from a pile, but never the same number that the other player took in the move directly before. The first move of the game is free. A player who has no allowed move loses. For how many of the pile sizes 1 to 60 does the player who moves first lose if both play perfectly?
- `rising`: A fair die is rolled until the last three rolls are strictly increasing, such as 2, 3, 6. What is the expected number of rolls?
- `race`: A fair coin is tossed until the last four tosses are HHTH, THTH or TTHH. What is the probability that the game ends with THTH?
- `words`: How many words of 12 letters have exactly four A, four B and four C, no two equal letters next to each other, and nowhere the three letters ABC directly behind each other?
- `paths`: A path goes from (0, 0) to (7, 7) in 14 steps. Each step adds 1 to x or adds 1 to y. How many paths never have x and y differ by more than 2 and never take three equal steps in a row?
"""
CHANCES_ANSWER = {"stones": 9, "rising": "46656/3781", "race": "31/96", "words": 314, "paths": 478}

# ---- network

PLACES = "ABCDEFGHIJKLM"
ROADS = [  # two places, minutes, lorries per hour
    ("A", "B", 17, 2), ("A", "C", 12, 2), ("A", "E", 18, 8), ("B", "C", 12, 4), ("B", "E", 8, 3),
    ("B", "F", 4, 7), ("C", "D", 4, 5), ("C", "F", 5, 6), ("C", "G", 6, 7), ("D", "E", 15, 2),
    ("D", "G", 19, 5), ("D", "H", 15, 6), ("E", "F", 7, 2), ("E", "I", 17, 7), ("F", "I", 7, 4),
    ("F", "J", 9, 5), ("G", "I", 16, 5), ("G", "K", 19, 2), ("H", "I", 3, 7), ("H", "K", 15, 3),
    ("H", "L", 17, 3), ("I", "J", 16, 2), ("I", "L", 12, 7), ("J", "K", 14, 3), ("J", "M", 18, 3),
    ("K", "M", 10, 5), ("L", "M", 6, 3),
]
NETWORK_ANSWER = {
    "direct": 42, "free_road": 26, "centre": 24, "two_centres": 15, "lorries": 11, "two_closed": 50, "round_trip": 127
}


def network_text() -> str:
    roads = "\n".join(f"{a}-{b}: {minutes} minutes, {lorries} lorries" for a, b, minutes, lorries in ROADS)
    return f"""The {len(PLACES)} places {PLACES[0]} to {PLACES[-1]} are connected by {len(ROADS)} roads. Every road can be used in both directions. The list gives the minutes that a drive on the road takes, and how many lorries it can carry per hour, both directions together.

{roads}

Answer these questions, each one on its own:

- `direct`: the minutes of the fastest way from A to {PLACES[-1]}?
- `free_road`: the same if one road of your choice may be driven once in 0 minutes?
- `centre`: a depot is built in one of the places, so that the fastest way from the depot to the place that is farthest from it takes as few minutes as possible. How many minutes are that?
- `two_centres`: the same with two depots, where every place is served from the depot that is faster for it?
- `lorries`: the largest number of lorries per hour that can go from A to {PLACES[-1]}, spread over any number of ways?
- `two_closed`: somebody closes two roads, chosen so that the fastest way from A to {PLACES[-1]} that is left takes as long as possible, but {PLACES[-1]} can still be reached. How many minutes does it take then?
- `round_trip`: the minutes of the fastest trip that starts in A, visits all other places and ends in A? Places and roads may be used more than once.
"""


def houses_text() -> str:
    clues = "\n".join(f"{number}. {clue[0]}" for number, clue in enumerate(CLUES, 1))
    return f"""Five houses stand in a row, numbered 1 to 5 from left to right. In each house lives one person with one pet and one drink. All of them are different.

People: {', '.join(NAMES)}. Pets: {', '.join(PETS)}. Drinks: {', '.join(DRINKS)}.

Exactly one of these {len(CLUES)} statements is false, all others are true:

{clues}

Find the number of the false statement and who lives where. There is exactly one solution. Give people, pets and drinks as lists in the order of the houses 1 to 5."""


# id -> text, form of the answer, right answer
PUZZLES = {
    "counting": (COUNT_TEXT, '{"orders": 0, "grids": 0, "numbers": 0, "draws": "0/1"}', COUNT_ANSWER),
    "houses": (
        houses_text(),
        '{"false_statement": 0, "people": ["", "", "", "", ""], "pets": ["", "", "", "", ""], "drinks": ["", "", "", "", ""]}',
        HOUSES_ANSWER,
    ),
    "crew": (crew_text(), json.dumps(dict.fromkeys(CREW_ANSWER, 0)), CREW_ANSWER),
    "replan": (replan_text(), json.dumps(dict.fromkeys(REPLAN_ANSWER, 0)), REPLAN_ANSWER),
    "chances": (
        CHANCES_TEXT, '{"stones": 0, "rising": "0/1", "race": "0/1", "words": 0, "paths": 0}', CHANCES_ANSWER
    ),
    "network": (network_text(), json.dumps(dict.fromkeys(NETWORK_ANSWER, 0)), NETWORK_ANSWER),
}
