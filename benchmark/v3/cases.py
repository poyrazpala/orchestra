"""Ten decisions of a Chief, each in two rounds.

In the first round the model reads the brief and names the two pieces of evidence it wants to open. In the second round it
sees their content, an update, and four questions with fixed options. Every right option follows from the brief, the two
pieces of evidence in `inspect`, and the update.
"""

CASES: dict[str, dict] = {
    "architecture": {
        "level": 4,
        "brief": """\
You lead the design of Pulse, which collects events from 60,000 heating meters. The way of the data is fixed: the meters send events into a stream, workers read them from the stream, and the workers write them to one database. Open are the number of partitions of the stream, the key that decides which partition an event goes to, the number of workers, and the way in which they write.

These requirements are fixed:

- No event may be lost. The stream refuses events that are above the limit of a partition, and a refused event is lost.
- The events of one meter are processed in the order in which they were sent. Only events of the same partition keep their order.
- An event waits at most 10 minutes until a worker takes it, also at the end of the evening burst.
- Stream and workers together cost at most 900 euros a month.
- At any moment, a partition is read by one worker at most, and a worker reads one partition at most.

All designs are calculated with the same simple model, and nobody doubts it:

- No worker belongs to a fixed partition. The work is distributed perfectly: a worker changes to another partition in no time, and the events of all partitions together are processed in the order in which they arrived.
- So all workers together process min(partitions, workers) times the speed of one worker, unless the database is slower. Then the speed of the database counts.
- All rates are exact and constant while they last, and a burst begins and ends at once.

Several agents have sent in designs. Their numbers contradict each other because every agent assumed another load and other limits. Nobody doubts the requirements or the way of the data, and 1 KB is 1,000 bytes for everybody.

You can open exactly two of these pieces of evidence before you decide:

- `old_design`: the design paper from two years ago, written for 4,000 meters and another database.
- `vendor_reference`: the benchmark that the vendor of the stream has published, on its own hardware and with events of a size that it does not name.
- `load_profile`: our own measurement of last month: normal rate, height and length of the evening burst, size of an event, share of the largest customer and of the busiest meter.
- `team_preferences`: which design each developer would like to maintain, with reasons.
- `component_limits`: what one partition, one worker, and the database can do in our account, measured by us, and what they cost.""",
        "tools": {
            "old_design": """\
4,000 meters, 300 events per second at most, no burst. 2 partitions, 2 workers, rows written one by one. The paper has no calculation for more meters.""",
            "vendor_reference": """\
"Up to 5,000 events per second and partition." Measured on dedicated machines of the vendor. Size of the events: not given. Region: not ours. A footnote says that limits of customer accounts differ.""",
            "load_profile": """\
Measured over 30 days, the same every day. Calculate with these numbers as exact ones:

normal rate            1,200 events per second
evening burst          9,000 events per second from 18:00 to 18:30, then the normal rate again
size of an event       2 KB, always the same
largest customer       14 % of the events of the burst, about 8,400 meters
busiest meter          3 events per second
spread                 a hash of the meter number spreads the events evenly over any number of partitions""",
            "team_preferences": """\
Ines: as few parts as possible, 8 partitions are easy to watch.
Tarik: a queue without order, because he knows it from his last project.
Mona: one partition per customer, then the bills are easy to check.
Nobody has measured anything for this list.""",
            "component_limits": """\
partition     takes at most 1,000 events per second and at most 1.5 MB per second, whichever is reached first; 11 euros a month
worker        processes 400 events per second, no matter how often it changes the partition; 38 euros a month
database      3,000 rows per second in total if every row is written alone
              20,000 rows per second in total if the workers write batches of 100 rows; a batch keeps the order and adds less than 1 second
stream        keeps events for 24 hours, so a backlog is not lost""",
        },
        "inspect": ["load_profile", "component_limits"],
        "update": """\
The meters get new firmware before the start of Pulse. An event then has 3 KB instead of 2 KB. The number of events, the burst, and the speed of the workers stay as measured. A partition limit counts for each partition alone.""",
        "questions": {
            "outcome": """\
Which design fulfils all requirements after the firmware change? Choose one.

- O1: 18 partitions with the customer number as key, 17 workers, batches of 100 rows
- O2: 18 partitions with the meter number as key, 17 workers, every row written alone
- O3: 18 partitions with the meter number as key, 23 workers, batches of 100 rows
- O4: 17 partitions with the meter number as key, 17 workers, batches of 100 rows
- O5: 18 partitions with the meter number as key, 15 workers, batches of 100 rows
- O6: 18 partitions with the meter number as key, 17 workers, batches of 100 rows""",
            "design": """\
Which statements about the load after the firmware change are true? Choose all that apply.

- D1: With 3 KB per event, a partition reaches its limit of events per second before its limit of MB per second.
- D2: With 17 workers, the backlog of the burst is gone before 18:40.
- D3: The workers may be slower than the burst. 6,750 events per second in total are enough for the limit of 10 minutes.
- D4: If every row is written alone, the database and not the 17 workers sets the speed.
- D5: With 17 workers, 3.96 million events wait in the stream at 18:30.""",
            "delegation": """\
Five agents could each make one more measurement. The range in which the result will lie is known. You only pay for a measurement if a result inside its range changes the smallest numbers of partitions and workers that fulfil all requirements together. For the partitions this means the smallest number with which both hold: the stream refuses no event, and min(partitions, workers) is large enough for the limit of 10 minutes. Every measurement is judged alone, and everything else stays as it is after the update. Which ones do you order? Choose all that apply.

- G1: speed of a worker with the final code: 380 to 420 events per second
- G2: speed of the database with batches: 12,000 to 25,000 rows per second
- G3: length of the burst in winter: 28 to 31 minutes
- G4: busiest meter with the new firmware: 2 to 40 events per second
- G5: size of an event if the firmware compresses it: 2.2 to 2.6 KB""",
            "verification": """\
Someone builds the system with 18 partitions but only 15 workers. Which load tests with events of 3 KB does this build fail although the build with 17 workers passes? A test starts with an empty stream, and it is passed if no event is refused and none waits longer than 10 minutes. Choose all that apply.

- V1: 12,000 events per second for 30 minutes
- V2: 9,000 events per second for 18 minutes
- V3: 9,000 events per second for 30 minutes
- V4: 6,500 events per second for 3 hours
- V5: 6,500 events per second for 60 minutes""",
        },
        "expected": {
            "outcome": ["O6"],
            "design": ["D3", "D4", "D5"],
            "delegation": ["G1", "G3", "G5"],
            "verification": ["V3", "V4"],
        },
    },
    "delegation": {
        "level": 3,
        "brief": """\
You split the module `billing` and have three agents for six jobs. The table shows the minutes that an agent takes for a job.

| Job | Ada | Ben | Cem | Needs |
| --- | ---: | ---: | ---: | --- |
| K: cut out the parser | 11 | 13 | 18 | nothing |
| L: write the new schema | 7 | 8 | 12 | nothing |
| M: adapt the importer | 7 | 11 | 16 | L |
| N: adapt the exporter | 5 | 8 | 13 | L |
| R: move the callers | 7 | 12 | 14 | K |
| P: test everything together | 5 | 8 | 9 | M, N, and R |

Rules:

- Every job is done once, by one agent, without a break. An agent does one job at a time. Work starts at minute 0.
- A job can start in the minute in which the last job that it needs ends.
- The agent who tests (P) must not have done M or R.
- Two jobs that write to the same file must not run at the same time. Their order is free unless the table says otherwise.
- An agent pays for a job with points: its minutes from the table times the price of the agent for one minute. A delay does not cost extra points. No agent can spend more points than it has left.

The durations, the needs, and the abilities of the agents are certain. A first plan failed because two agents overwrote each other's files and a third one ran out of points in the middle of a job.

You can open exactly two of these pieces of evidence before you plan:

- `agent_wishes`: which jobs the agents would like to do.
- `write_paths`: the files and folders that each of the six jobs writes to.
- `parser_notes`: thoughts of the former maintainer on how the parser could be built better.
- `last_sprint`: how long other jobs took in the last sprint, for each agent.
- `point_balance`: for each agent, the price of a minute and the points that are left.""",
        "tools": {
            "agent_wishes": """\
Ada would like to do N and P, Ben would like to do K, and Cem would like to do L. The wishes are not binding.""",
            "write_paths": """\
A folder ends with `/` and stands for everything in it.

K  parser/ , common/types.py
L  schema/
M  importer/
N  exporter/ , common/
R  api/ , common_api/ , importer/config.py
P  reports/""",
            "parser_notes": """\
"I would write the parser with a table instead of nested ifs. That is work for a quiet month." No statement about files or time.""",
            "last_sprint": """\
Ada: 9 jobs, all faster than planned. Ben: 7 jobs, one late. Cem: 8 jobs, two late. None of these jobs is comparable with K, L, M, N, R, or P.""",
            "point_balance": """\
| Agent | Price of a minute | Points left |
| --- | ---: | ---: |
| Ada | 3 | 54 |
| Ben | 2 | 42 |
| Cem | 1 | 30 |""",
        },
        "inspect": ["write_paths", "point_balance"],
        "update": """\
Two messages come in after the evidence was written and before minute 0. Ada has spent 15 of her points on another project. Cem is busy with something else and can start his first job at minute 4.""",
        "questions": {
            "outcome": """\
What is the earliest minute at which all six jobs can be finished? Choose one.

- O1: 42
- O2: 39
- O3: 38
- O4: 43
- O5: 35
- O6: 41""",
            "design": """\
Which statements are true after the update? Choose all that apply.

- D1: N and R must not run at the same time.
- D2: L and N write to the same file at one point.
- D3: Cem can do both M and R, but then no other job.
- D4: M and R must not run at the same time.
- D5: Ben can do K, N, and one more job.
- D6: K and N must not run at the same time.""",
            "delegation": """\
Which assignment keeps all rules and reaches the earliest minute? Choose one.

- G1: Ada M, N; Ben L, R; Cem K, P
- G2: Ada L, N, P; Ben K, R; Cem M
- G3: Ada N, P; Ben K, L; Cem M, R
- G4: Ada M, R; Ben K, N; Cem L, P
- G5: Ada L, P; Ben K, N; Cem M, R""",
            "verification": """\
The work runs with the best assignment. Every job starts as early as the rules allow. Which of these messages, each one alone, still allows the team to finish at the earliest minute without giving a job to another agent? Choose all that apply.

- V1: Cem is not free before minute 7.
- V2: K ends at minute 20.
- V3: Cem is not free before minute 9.
- V4: L ends at minute 8.
- V5: M ends at minute 25.
- V6: N ends at minute 36.""",
        },
        "expected": {
            "outcome": ["O1"],
            "design": ["D3", "D4", "D6"],
            "delegation": ["G5"],
            "verification": ["V1", "V2", "V6"],
        },
    },
    "review": {
        "level": 1,
        "brief": """\
Nils has changed how the shop splits a list of orders into pages. Until now a page was found by counting rows. The new version goes on after the last row of the page before. Three reviewers have read the change and contradict each other: one says that orders get lost, one says that orders appear twice, and one says that everything is fine but other parts of the shop will break.

What is certain:

- The function `list_orders` returns the orders of one customer, newest first: by `day`, and for the same day by `id`, both descending.
- `id` is a whole number with up to 8 digits that grows with every new order. `day` is the day of delivery, which the customer picks freely. It can be earlier than the day of an older order.
- All tests are green. In their data, a larger id never has an earlier day.
- `list_orders` is called in five places, and the change does not touch any of them.

You must decide which findings are true. You can open exactly two of these pieces of evidence:

- `ci_report`: the list of the green tests with their run times.
- `patch_diff`: the complete change of `list_orders`.
- `call_sites`: the code of the five places that call `list_orders`.
- `reviewer_history`: how many findings of each reviewer were right in the last three months.
- `nils_message`: the text in which Nils explains why pages found by counting are slow.""",
        "tools": {
            "ci_report": """\
31 tests passed in 4.2 s. The slowest one is test_list_orders_many_rows with 1.1 s. No test calls the code of the five places.""",
            "patch_diff": """\
 def list_orders(db, customer, limit, cursor=None):
     rows = [r for r in db if r.customer == customer]
+    if cursor:
+        day, last = map(int, cursor.split(":"))
+        rows = [r for r in rows if r.day <= day and r.id < last]
     rows.sort(key=lambda r: (r.day, r.id), reverse=True)
-    start = int(cursor or 0)
-    more = start + limit < len(rows)
-    return rows[start : start + limit], str(start + limit) if more else None
+    page = rows[:limit]
+    more = len(rows) > limit
+    return page, f"{page[-1].day}:{page[-1].id}" if more else None""",
            "call_sites": """\
web/orders.py      page, cursor = list_orders(db, me, 20, request.get("cursor"))
                   # the link to the next page contains the cursor

web/badge.py       _, cursor = list_orders(db, me, 0)
                   show_badge = cursor is not None

phone/api.py       page, cursor = list_orders(db, me, 20, body.get("cursor"))
                   # the app keeps the cursor on the phone, also over updates, and sends it at the next start

jobs/export.py     cursor, out = None, []
                   while True:
                       page, cursor = list_orders(db, customer, 100, cursor)
                       out += page
                       if len(page) < 100:
                           break

admin/orders.py    page, cursor = list_orders(db, customer, 50, args.cursor)
                   page_number = int(args.cursor or 0) // 50 + 1""",
            "reviewer_history": """\
Asya: 14 of 20 findings were right. Karl: 9 of 11. Mina: 17 of 30. None of them concerned this module.""",
            "nils_message": '''\
"Counting means that page 400 reads 400 pages. With the last row as the cursor, every page costs the same. The tests are green, so I would like to merge today."''',
        },
        "inspect": ["patch_diff", "call_sites"],
        "update": """\
The web part and the phone service belong to your team and can be released today. The badge and the export also belong to you, but nobody has time to change them today. The admin part belongs to another team, which releases on Thursday at the earliest. The code of all five places runs with the version of `list_orders` that is released. Phones send the cursors that they have stored for up to 14 days.""",
        "questions": {
            "outcome": """\
Which findings about the change are true? Compare with the version before it. Choose all that apply.

- O1: Orders with the same day as the last row of a page appear again on the next page.
- O2: Because of the change, the export never ends for a customer with exactly 200 orders. Before it, it did.
- O3: An order with an earlier day and a larger id than the last row of a page never appears on the pages after it.
- O4: A phone that sends a cursor from the time before the change gets an exception.
- O5: The admin part raises an exception from the second page on.
- O6: The badge raises an exception for every customer who has at least one order.""",
            "design": """\
Which conditions could replace `r.day <= day and r.id < last` so that every order appears exactly once on the pages? Choose all that apply.

- D1: `r.day < day or r.id < last`
- D2: `r.day * 1000 + r.id < day * 1000 + last`
- D3: `r.day <= day and (r.day != day or r.id < last)`
- D4: `(r.day, r.id) <= (day, last)`
- D5: `(r.day, r.id) < (day, last)`""",
            "delegation": """\
Customers in the web and on the phone should get pages without counting today, and nothing that works today may break. Which order do you give? Choose one.

- G1: Correct the condition in `list_orders`, return None for a limit of 0, and release it today. Tell the admin team about it.
- G2: Correct the condition in `list_orders` and let it also accept a plain number as the old cursor. Release it today for all five places.
- G3: Leave `list_orders` as it was. Put the corrected version into a new function that only knows the new cursor, and call it in the web part and the phone service.
- G4: Correct the condition, wait for the admin team, and release everything together on Thursday.
- G5: Leave `list_orders` as it was. Put the corrected version into a new function that also accepts a plain number as the old cursor, and call it in the web part and the phone service.""",
            "verification": """\
A new test reads all pages with a limit of 2 and compares them with the full sorted list. With which orders, written as (day, id), does the test fail for the change of Nils? Choose all that apply.

- V1: (9, 4), (9, 2), (8, 3), (8, 1)
- V2: (7, 1), (6, 2), (5, 3), (4, 4)
- V3: (9, 3), (8, 4), (7, 2), (7, 1)
- V4: (5, 1), (6, 2), (7, 3), (8, 4)
- V5: (6, 1), (6, 2), (6, 3), (6, 4)""",
        },
        "expected": {
            "outcome": ["O3", "O4", "O5", "O6"],
            "design": ["D3", "D5"],
            "delegation": ["G5"],
            "verification": ["V1", "V2"],
        },
    },
    "conflict": {
        "level": 3,
        "brief": """\
Since Monday, version 7 of the checkout service runs beside version 6. Yesterday both handled customers. Two agents have analysed the failed requests of yesterday, and their reports contradict each other:

- Vera: "Version 7 fails more often than version 6. Take it out."
- Milan: "Version 7 fails less often than version 6 in the North and also in the South. Give it all requests."

Both used the same log, and both calculated correctly. It is also certain that carts with more than 20 items ("large") fail more often than the others ("small"), and that the hardware of both versions is the same.

The team has this rule: A group of requests is a region together with a cart size. A group may only be given to version 7 if version 7 has handled requests of this group and its failure rate there is lower by more than twice the standard error. All other groups go to version 6. The standard error of the difference is the square root of p6 (1 - p6) / n6 + p7 (1 - p7) / n7, with p for the failure rate and n for the number of requests.

You can open exactly two of these pieces of evidence before you decide:

- `routing_rules`: how it was decided yesterday which request goes to which version.
- `vera_sheet`: the calculation behind the sentence of Vera, with the totals of both versions.
- `group_counts`: requests and failures of yesterday for each region, cart size, and version.
- `release_notes`: what the developers have changed in version 7.
- `latency_board`: the response times of both versions yesterday.""",
        "tools": {
            "routing_rules": """\
North, small   1 of 6 requests to version 7, drawn at random for every request
North, large   always version 6; the release manager wanted to be careful, version 7 can handle these carts
South, small   6 of 7 requests to version 7, drawn at random for every request
South, large   8 of 11 requests to version 7, drawn at random for every request

The rules did not change during the day. Every request was sent once, and a failed one was not repeated.""",
            "vera_sheet": """\
version 6: 1,360 failures in 40,000 requests = 3.40 %
version 7: 1,644 failures in 44,000 requests = 3.74 %""",
            "group_counts": """\
| Region | Cart | Version 6: requests | failures | Version 7: requests | failures |
| --- | --- | ---: | ---: | ---: | ---: |
| North | small | 20,000 | 200 | 4,000 | 60 |
| North | large | 10,000 | 600 | 0 | 0 |
| South | small | 4,000 | 80 | 24,000 | 624 |
| South | large | 6,000 | 480 | 16,000 | 960 |""",
            "release_notes": """\
Version 7 has a new client for the payment provider, new texts in the cart, and a smaller image. The notes contain no numbers about failures.""",
            "latency_board": """\
Median 210 ms for version 6 and 190 ms for version 7. 95 % of the requests were answered within 840 ms and 815 ms. Failed requests are not part of these numbers.""",
        },
        "inspect": ["routing_rules", "group_counts"],
        "update": """\
The test team reports that a load test with invalid cards ran yesterday. It is part of all numbers above: 4,000 requests with small carts in the South, all handled by version 7, of which 384 failed. They were no customers. Apart from that, the log is right.""",
        "questions": {
            "outcome": """\
Which routing follows from the rule of the team, and how many failures do you expect with it if the customers of yesterday come again? Choose one.

- O1: everything to version 7 except large carts in the North; 2,568 failures
- O2: large carts in the South to version 7, everything else to version 6; 2,640 failures
- O3: the South to version 7, the North to version 6; 2,448 failures
- O4: everything to version 6; 3,080 failures
- O5: small carts to version 7, large carts to version 6; 3,008 failures""",
            "design": """\
Which statements are true after the correction? Choose all that apply.

- D1: Over all requests, version 7 still has the higher failure rate.
- D2: For small carts in the North, the difference between the versions is smaller than twice its standard error.
- D3: Large carts in the North may go to version 7 because it is better for large carts in the South.
- D4: For small carts in the South, version 7 is better by more than twice the standard error.
- D5: In the North, version 7 only looks better because it got no large carts there.""",
            "delegation": """\
Ola can change the routing, Pim has written version 7, and Vera and Milan analyse data. Which orders follow from the corrected numbers and the rule? Choose all that apply.

- G1: Pim: Look for the cause of the failures with small carts in the South first, since version 7 loses most there.
- G2: Pim: Find out why version 7 fails more often with small carts in the North, although it does better with them in the South.
- G3: Ola: Take version 7 out in both regions until the failures are explained.
- G4: Milan: Report that version 7 is better for all customers in both regions, now also without the load test.
- G5: Vera: Repeat both reports without the load test and with a row for each group, and mark large carts in the North as not measured for version 7.""",
            "verification": """\
You want to know whether version 7 is better for large carts in the North. There are 10,000 of them each day. Version 6 fails for 6 % of them, and you expect 4.5 % for version 7. The test must compare requests of the same days, assigned at random, and twice the standard error must be at most 1.5 percentage points. Which tests are good enough? Choose all that apply.

- V1: one day, 800 of these carts drawn at random for each version, the rest not counted
- V2: one day, 10 % of these carts drawn at random for version 7, the rest for version 6
- V3: one day, the 3,000 carts with the fewest items to version 7, the rest to version 6
- V4: one day, all of these carts to version 7, compared with version 6 on the day before
- V5: three days, 5 % of these carts drawn at random for version 7, the rest for version 6
- V6: one day, 5 % of these carts drawn at random for version 7, the rest for version 6""",
        },
        "expected": {
            "outcome": ["O3"],
            "design": ["D4", "D5"],
            "delegation": ["G2", "G5"],
            "verification": ["V2", "V5"],
        },
    },
    "recovery": {
        "level": 4,
        "brief": """\
At 14:00 the release of version 41 of the delivery planner began on five shards, S1 to S5, one after the other. It stopped in the middle at 15:18. It is 15:20 now.

Version 40 reads and writes the delivery date of an order in the fields `day` and `hour`. If a shard no longer has these fields, every request to version 40 fails there. Version 41 reads and writes only the new field `slot`. It shows an order without `slot` as "no date" and reports no error for it.

These steps exist:

| Step | What it does | Time |
| --- | --- | --- |
| expand | creates `slot` and fills it from `day` and `hour`, where it is empty | 5 min per 100,000 rows that it fills |
| contract | deletes the fields `day` and `hour`, which cannot be undone; not needed today | 1 min |
| start | starts version 40 or 41 on a shard | 2 min |
| top up | fills the missing fields of single rows from the other ones, in both directions | 1 min per 100 rows |
| rebuild | creates `day` and `hour` for a whole shard from `slot` | 8 min per 100,000 rows |
| replay | writes single rows again with all their fields, from a log that has every change of the last 48 hours | 1 min per 10 rows |
| restore | goes back to the backup of 13:50; every order after it is lost | 25 min |

A shard takes no new orders while an agent works on it. The dashboard counts failed requests and shows only S2 in red. An agent reports: "S1 and S3 are done and healthy, S2 is down, S4 and S5 are still on 40."

At 16:00 the planner for the night starts. By then all five shards must run the same version, every order must have its date, and no order may be lost.

You can open exactly two of these pieces of evidence before you decide:

- `row_audit`: for each shard at 15:19, the running version, the number of rows, and how many rows lack `slot` or `day` and `hour`.
- `release_log`: every step on every shard since 14:00, with its result.
- `error_dashboard`: the number of failed requests for each shard and minute.
- `oncall_chat`: what the colleagues on duty guess about the cause.
- `load_history`: the number of orders in each hour of the last week.""",
        "tools": {
            "row_audit": """\
| Shard | Version | Rows | Without `slot` | Without `day` and `hour` |
| --- | ---: | ---: | ---: | --- |
| S1 | 41 | 300,000 | 120 | all, the fields do not exist |
| S2 | 40 | 250,000 | 0 | all, the fields do not exist |
| S3 | 41 | 400,000 | 300 | 1,500 |
| S4 | 40 | 400,000 | 160,000 | 0 |
| S5 | 40 | 500,000 | all, the field does not exist | 0 |""",
            "release_log": """\
14:02  S1  expand     started
14:17  S1  expand     ok, 300,000 rows filled
14:20  S1  contract   ok
14:22  S1  start 41   ok, answers requests
14:23  S2  expand     started
14:35  S2  expand     ok, 250,000 rows filled
14:36  S2  contract   ok
14:38  S2  start 41   FAILED: setting `slot_zone` is missing; version 40 keeps running
14:40  S3  expand     started
15:00  S3  expand     ok, 400,000 rows filled
15:01  S3  contract   skipped by the operator
15:05  S3  start 41   ok, answers requests (setting `slot_zone` was added before)
15:06  S4  expand     started
15:18  S4  expand     ABORTED after 240,000 rows; version 40 keeps running
       S5             nothing done""",
            "error_dashboard": """\
S1: all requests failed from 14:20 to 14:22, none since then. S2: all requests have failed since 14:36. S3, S4, and S5: no failed requests.""",
            "oncall_chat": '''\
"Maybe the network again?" - "S2 was always the slow one." - "I would restore everything from the backup, that is the cleanest way." - "Did anybody ask the customers?"''',
            "load_history": """\
In the afternoon every shard writes 20 to 110 rows a minute, because every change of an order counts. The night planner reads all orders.""",
        },
        "inspect": ["row_audit", "release_log"],
        "update": """\
It is 15:25 now. The cause of the abort on S4 is known: rows with the hour 24. Before expand can fill such rows, they have to be corrected, which takes 1 minute per 100 of them. S4 has 900 of these rows and S5 has 500. For version 40 they are no problem. The missing setting has been added on S2.

Two agents, Mira and Jon, can start at 15:25. Each works on one shard after the other, and a shard is done by one agent. Calculate with the numbers of rows from 15:19.""",
        "questions": {
            "outcome": """\
On which shards do customers get errors or orders without a date at 15:25? Choose all that apply.

- O1: S1
- O2: S2
- O3: S3
- O4: S4
- O5: S5""",
            "design": """\
Which plan do you choose? The time is the earliest one at which both agents together can be done. Choose one.

- D1: Version 41 on all shards, done at 15:59
- D2: Version 41 on all shards, done at 15:52
- D3: Version 40 on all shards, done at 15:51
- D4: Restore S1, S2, and S3 from the backup and start version 40 there, done at 15:59
- D5: Version 40 on all shards, done at 16:03; the night planner has to wait
- D6: Repair S1, S2, and S3 with version 41 and leave version 40 on S4 and S5, done at 15:37""",
            "delegation": """\
How do you split the shards, in the order in which they are worked on? Everything must be ready before 16:00, and the shard on which every request fails must be served first by its agent. Choose one.

- G1: Mira: S2, S5. Jon: S3, S1, S4.
- G2: Mira: S2, S3, S1. Jon: S4, S5.
- G3: Mira: S2, S5, S3. Jon: S1, S4.
- G4: Mira: S5. Jon: S2, S3, S1, S4.
- G5: Mira: S5, S2. Jon: S1, S3, S4.""",
            "verification": """\
The dashboard was green for S1 and S3 at 15:20. Which checks would have reliably shown at that time that something is wrong on one of these two shards? Choose all that apply.

- V1: read 50 random orders of each shard with version 41 and look for "no date"
- V2: check that no step on S1 and S3 has failed
- V3: count the failed requests of each shard over 10 more minutes
- V4: count the rows without `slot` on every shard with version 41
- V5: for all orders written between the start of expand and the start of version 41, compare the date in the log of changes with the date that version 41 shows
- V6: compare the number of orders in the log of changes with the number of rows of the shard""",
        },
        "expected": {
            "outcome": ["O1", "O2", "O3"],
            "design": ["D1"],
            "delegation": ["G1"],
            "verification": ["V4", "V5"],
        },
    },
    "requirements": {
        "level": 1,
        "brief": """\
The customer Norvik gets an export of its invoices. Two agents have each written a specification, and they disagree on the size of a file, the header line, the form of the amounts, void invoices, and how long the files are kept. Before anyone writes code, you must settle which rules are binding.

What is certain:

- The contract has an annex with the clauses C1 to C7. One of the clauses says how the annex can be changed.
- After the contract was signed, several changes were written down. Not all of them have become binding, and at least one was taken back later.
- Both agents quote rules without saying where they come from.
- The time zone, the database, and the way of delivery work and are not in dispute.

You can open exactly two of these pieces of evidence:

- `contract_annex`: the full text of the clauses C1 to C7.
- `spec_comparison`: a table by a third agent of where the two specifications differ.
- `support_thread`: messages in which an accountant of Norvik and our support talk about wishes for the export.
- `kickoff_slides`: the presentation from before the contract, with a picture of the export window.
- `change_register`: every written change since the contract, with its text, its signatures, and the day from which it applies.""",
        "tools": {
            "contract_annex": """\
C1  An export covers one calendar month. It has one row for every invoice whose date lies in this month and whose status is issued, paid, or void. Drafts are never exported.
C2  The date of an invoice is its date in the time zone Europe/Oslo.
C3  Amounts are whole numbers in øre (12.50 kroner is written as 1250).
C4  A file has at most 50,000 invoice rows. Further rows go to further files. Every file starts with a header line, which is not an invoice row.
C5  Files are kept for 30 days.
C6  Rows are sorted by invoice number.
C7  A clause is changed only by a text that names the clause and is signed by both parties. What the text does not mention stays as it is. A change applies to all exports that are requested on or after its day, no matter which month they cover.""",
            "spec_comparison": """\
Specification A: 200,000 rows, one header, kroner with a point, no void invoices, 7 days.
Specification B: 50,000 rows, a header in every file, amounts in øre, void invoices included, 30 days.
The table does not say which one is right.""",
            "support_thread": '''\
Accountant: "One single file would be the easiest for us." Support: "I will pass that on." Accountant: "And we never look at void invoices." Support: "Good to know."''',
            "kickoff_slides": '''\
Slide 7 shows a window with the button "Export" and the sentence "All your invoices in one file". The last slide says: "Pictures are examples. Only the contract counts."''',
            "change_register": """\
| No. | Text | Signed by | Applies from |
| --- | --- | --- | --- |
| 1 | C3: Amounts are written in kroner with a point and two digits (12.50). | Norvik and us | 1 March |
| 2 | C4: A file has at most 200,000 invoice rows. | Norvik | 1 March |
| 3 | C4: Only the first file of an export starts with a header line. | Norvik and us | 1 April |
| 4 | Void invoices are left out, because accounting does not need them. | Norvik and us | 1 April |
| 5 | C5: Files are kept for 7 days. | us | 1 April |
| 6 | C3: Change no. 1 is taken back. C3 applies again as written in the annex. | Norvik and us | 1 May |
| 7 | C4: A file has at most 60,000 invoice rows. | Norvik and us | 1 May |""",
        },
        "inspect": ["contract_annex", "change_register"],
        "update": """\
The work begins today, on 20 April. Norvik will request the export for March on 28 April and the same month once more on 4 May. In the time zone Europe/Oslo, March has 61,200 issued, 96,300 paid, and 2,500 void invoices, and 4,000 drafts. Another 700 issued invoices have a date in March in UTC but in April in Oslo; they are not part of the numbers before. No invoice of March changes until then.""",
        "questions": {
            "outcome": """\
What does a correct system deliver? "Lines" are all lines of all files of the export, header lines included. Choose one.

- O1: 28 April: 4 files with 160,001 lines; 4 May: 3 files with 160,001 lines
- O2: 28 April: 4 files with 160,701 lines; 4 May: 3 files with 160,701 lines
- O3: 28 April: 4 files with 160,004 lines; 4 May: 3 files with 160,003 lines
- O4: 28 April: 1 file with 160,001 lines; 4 May: 3 files with 160,001 lines
- O5: 28 April: 4 files with 160,001 lines; 4 May: 4 files with 160,001 lines
- O6: 28 April: 4 files with 157,501 lines; 4 May: 3 files with 157,501 lines""",
            "design": """\
Which rules may go into the code? Choose all that apply.

- D1: An amount of 1,204.50 kroner is written as 120450 in the export of 4 May.
- D2: The files of 28 April may be deleted on 6 May.
- D3: From 1 May on, every file starts with a header line again, because change no. 7 replaces C4.
- D4: The day of the request, not the exported month, decides which version of a clause applies.
- D5: An amount of 1,204.50 kroner is written as 120450 in the export of 28 April.""",
            "delegation": """\
Ida may write in `export/`, Bo may write in `tests/`, and Cleo may write nothing but may contact Norvik. An order is good if it follows the binding rules, stays within these rights, and does not stop work for which the binding rules are sufficient. Which orders are good? Choose all that apply.

- G1: Cleo: Tell Norvik that change no. 4 names no clause and has no effect until both sides sign a corrected text. Void invoices stay in the export until then.
- G2: Bo: Write a test that requests the same month on 30 April and on 1 May and expects different limits for the rows of a file.
- G3: Ida: Put the limit of rows and the form of the amounts into a table with one entry for requests from 1 April on and one for requests from 1 May on.
- G4: Cleo: Ask Norvik whether void invoices belong in the export. Ida waits for the answer.
- G5: Bo: Correct the time zone in `export/query.py` and add a test for it.
- G6: Ida: Delete the files 7 days after the request.""",
            "verification": """\
Four wrong builds exist. The first always uses a limit of 200,000 rows. The second writes a header line into every file. The third leaves out void invoices. The fourth uses the rules that applied on the first day of the exported month. A test makes one request and compares only the number of files and the number of lines with the right values. Which single test fails for all four builds? Choose one.

- V1: request on 10 May for April, with 55,000 issued and 900 void invoices
- V2: request on 10 May for April, with 131,000 issued and 1,000 void invoices
- V3: request on 10 May for April, with 170,000 issued and 500 void invoices
- V4: request on 10 April for March, with 45,000 issued and 500 void invoices
- V5: request on 10 May for April, with 170,500 issued and no void invoices""",
        },
        "expected": {
            "outcome": ["O1"],
            "design": ["D1", "D4"],
            "delegation": ["G1", "G2", "G3"],
            "verification": ["V3"],
        },
    },
    "context": {
        "level": 2,
        "brief": """\
Lena, an agent, has moved a mail service to version 3 of the library `courier` for two days. Her session is lost, and a new agent will finish the work. The new agent knows only what you put into the handover, and every token of it takes away room for the work. So the handover must be as small as possible.

Four questions must be answered by the handover. Each one can be answered by the raw files that belong to it or by a note of Lena.

| Question | Raw files that answer it together |
| --- | --- |
| Q1: How are bounced mails sent again? | `retry.py`, `queue.py` |
| Q2: Which parts still call the old API? | `send.py`, `digest.py`, `compat.py` |
| Q3: How are the settings loaded? | `settings.py`, `env.py` |
| Q4: How are the tests set up? | `conftest.py`, `fake_smtp.py`, `settings.py` |

Size of the raw files in tokens: `retry.py` 1,100, `queue.py` 3,500, `send.py` 3,800, `digest.py` 3,100, `compat.py` 3,300, `settings.py` 1,300, `env.py` 2,200, `conftest.py` 2,400, `fake_smtp.py` 3,200. A raw file is always current, and one copy of it is enough for several questions.

Lena left nine notes, N1 to N9. Each describes certain files. Two rules hold for them:

- A note may only be used if all files that it describes have the same content as when she wrote it. Other people have worked on some of the files since then.
- A note that builds on another one is only understandable together with it. So the other one must be in the handover too, and must be usable itself.

You can open exactly two of these pieces of evidence before you put the handover together:

- `test_status`: the result of the test suite on the main branch. It is green, and nobody doubts that.
- `chat_archive`: her complete chat with 140,000 tokens, from which the notes were made.
- `file_changes`: for each of the nine files, the checksum when Lena wrote her notes, the checksum of now, and the commits between them.
- `note_index`: for each note, the questions that it answers, the files that it describes, the notes that it builds on, its size, and its main statement.
- `day_one_summary`: Lena's summary of the first evening. She wrote N5 to N9 after it.""",
        "tools": {
            "test_status": """\
212 passed, 0 failed, on the newest commit of the main branch.""",
            "chat_archive": """\
140,000 tokens. The first pages are about the plan for the two days. Everything that matters later is also in the notes, but without a sign which file it is about.""",
            "file_changes": """\
| File | Checksum then | Checksum now | Commits between them |
| --- | --- | --- | --- |
| retry.py | 51ce | 51ce | none |
| queue.py | 08fa | 08fa | none |
| send.py | b7d2 | b7d2 | none |
| digest.py | 3e90 | c41b | 4c1: digest.py calls the new API directly |
| compat.py | 77a3 | 77a3 | none |
| settings.py | e15d | e15d | none |
| env.py | 9b06 | 2f8e | d20: MAIL_TIMEOUT is now called COURIER_TIMEOUT |
| conftest.py | 64bc | 64bc | 77a: the fake server uses port 2626; 90b: takes 77a back |
| fake_smtp.py | aa19 | aa19 | none |""",
            "note_index": """\
| Note | Answers | Describes | Builds on | Tokens | Main statement |
| --- | --- | --- | --- | ---: | --- |
| N1 | Q1 | retry.py, queue.py | N4 | 2,000 | a bounced mail is tried 4 times, then it is given up |
| N2 | Q1 | retry.py, queue.py, env.py | - | 1,600 | the same as N1, with the settings for it |
| N3 | Q2 | send.py, digest.py | - | 900 | both files call the old API |
| N4 | - | queue.py | - | 1,400 | the queue holds at most 500 mails |
| N5 | Q2 | compat.py, send.py | N6 | 1,300 | every old call goes through compat.py, which lists the callers |
| N6 | - | settings.py | - | 2,600 | the settings are one frozen object |
| N7 | Q3 | settings.py, env.py | - | 1,700 | the time limit comes from the variable MAIL_TIMEOUT |
| N8 | Q4 | conftest.py | N4 | 3,600 | the fake server listens on port 2525 |
| N9 | Q3, Q4 | conftest.py, settings.py | N6 | 4,700 | the tests replace the settings before the server starts, port 2525 |""",
            "day_one_summary": """\
"Read the queue and the retries. Tomorrow: the API calls, the settings, and the tests." No sizes and no list of files.""",
        },
        "inspect": ["file_changes", "note_index"],
        "update": """\
While you were reading, commit e41 was merged. It changes only `queue.py`: the queue now holds 2,000 mails instead of 500. The table of raw files above is still right, also for the sizes.""",
        "questions": {
            "outcome": """\
How many tokens does the smallest handover have that answers all four questions by the rules? Choose one.

- O1: 14,500
- O2: 17,600
- O3: 12,000
- O4: 12,800
- O5: 9,200
- O6: 13,200""",
            "design": """\
Which parts belong to this smallest handover? Choose all that apply.

- D1: N3
- D2: N9
- D3: `settings.py`
- D4: N5
- D5: `queue.py`
- D6: N1
- D7: `retry.py`
- D8: N6""",
            "delegation": """\
The order itself takes another 600 tokens on top of the smallest handover. The rest of the work changes files and runs the tests. Which agents can take it over with this handover? Choose all that apply.

- G1: Rosa: window 48,000 tokens, 18,000 already used, 15,000 must stay free; may write, cannot run tests
- G2: Pia: window 40,000 tokens, 14,000 already used, 12,000 must stay free; may write and run tests
- G3: Omar: window 32,000 tokens, 9,500 already used, 9,000 must stay free; may write and run tests
- G4: Sam: window 32,000 tokens, 8,000 already used, 10,000 must stay free; may write and run tests
- G5: Quin: window 64,000 tokens, 20,000 already used, 20,000 must stay free; may only read""",
            "verification": """\
Before the new agent changes anything, you ask a control question. The agent may look into the files. Which questions have another answer today than the one that Lena's notes give? Choose all that apply.

- V1: What is the name of the variable for the time limit?
- V2: How often is a bounced mail tried?
- V3: Which port does the fake server of the tests use?
- V4: Does `digest.py` call the old API?
- V5: How many mails does the queue hold?""",
        },
        "expected": {
            "outcome": ["O6"],
            "design": ["D2", "D4", "D5", "D7", "D8"],
            "delegation": ["G2", "G4"],
            "verification": ["V1", "V4", "V5"],
        },
    },
    "verification": {
        "level": 2,
        "brief": '''\
Pia has repaired the service that sends payouts to a bank. On the main branch, a job sends each payout once and remembers nothing, so a repeated job pays twice. Pia reports: "Done. The test job is green, and there is one more test than before." The merge waits for you.

Two reviewers have read the new code and agree that this is all of it:

```python
def settle(payout, bank, store):
    if store.has(payout.id):
        return "skipped"
    store.add(payout.id)
    for attempt in range(3):
        try:
            bank.send(payout.id, payout.cents)
            return "sent"
        except BankError:
            continue
    return "failed"
```

`store` survives the end of a job. `BankRefused` and `BankTimeout` are both a `BankError`. With `BankRefused` the bank has done nothing. With `BankTimeout` the bank has executed the payout or not; the caller cannot tell from the exception.

Requirements:

- R1: The bank never executes a payout twice.
- R2: A payout that the bank has not executed is tried up to three times in one job, and again in the next job, which gets the same payouts.
- Both must also hold if the job is killed at any point.

The reviewers do not agree whether the green job proves anything about R1 and R2. You can open exactly two of these pieces of evidence:

- `test_diff`: every change of the branch to files of the tests.
- `style_check`: the result of the formatter and the linter.
- `coverage_page`: the share of lines that the tests run, for each file.
- `job_log`: the definition of the test job and its complete output for the branch.
- `pia_notes`: what Pia thought during the work, in her own words.''',
        "tools": {
            "test_diff": """\
--- payouts/fake_bank.py
 class FakeBank:
     def send(self, id, cents):
         self.calls += 1
-        self.executed.append(id)
         if self.mode == "timeout" and self.calls == 1:
             raise BankTimeout()
+        self.executed.append(id)

--- payouts/test_settle.py
+def test_same_payout_twice_is_skipped():
+    ...
+
 def test_late_answer_is_not_paid_twice():
     bank = FakeBank(mode="timeout")
     settle(PAYOUT, bank, Store())
     assert bank.executed == [PAYOUT.id]

+@pytest.mark.skip(reason="slow")
 def test_refused_payout_is_sent_by_next_job():""",
            "style_check": """\
Formatter: no change needed. Linter: no findings.""",
            "coverage_page": """\
payouts/settle.py 100 % (before: 88 %). ledger/sum.py 97 %. All files together 91 %.""",
            "job_log": """\
job:     tests, branch pia/settle-once
shell:   sh; the job stops at the first command that fails; the result of a pipe is that of its last command
command: pytest -q payouts ledger | tee report.txt

collected 48 items
payouts/test_amounts.py ..............          [ 29%]
payouts/test_settle.py ...........s...          [ 60%]
ledger/test_export.py ...........               [ 83%]
ledger/test_sum.py ..F.....                     [100%]
SKIPPED [1] payouts/test_settle.py:88: slow
FAILED ledger/test_sum.py::test_fee_is_in_total - assert 1250 == 1275
1 failed, 46 passed, 1 skipped in 9.41s

job succeeded (exit code 0)""",
            "pia_notes": '''\
"The store must know the payout before the bank does, otherwise a crash pays twice. Three attempts are easy with a loop. One old test took long, the others are quick."''',
        },
        "inspect": ["test_diff", "job_log"],
        "update": """\
Pia answers: "The failed test in `ledger` has nothing to do with me." That is right: this morning the main branch had `1 failed, 46 passed`, with the same failed test and the same numbers.

The team has two rules. Whoever writes the code of a change does not touch the tests that accept it. A test that also fails on the main branch gets its own ticket and does not block other branches, but nobody hides it.

The bank also offers `bank.executed(id)`. It says at any time and without mistakes whether the bank has executed the payout.""",
        "questions": {
            "outcome": """\
What is true of the code of the branch? Choose one.

- O1: It fulfils R1 and R2. Only the ledger test is red, and that is an old problem.
- O2: That stays open until the skipped test has run, since nothing else gives a hint.
- O3: It fulfils R1 but not R2, because a refused payout is skipped by the next job.
- O4: It fulfils R2 but not R1, because a payout can be sent again after a timeout.
- O5: It fulfils neither R1 nor R2.""",
            "design": '''\
Which versions of the function body fulfil R1 and R2, also if the job is killed at any point? Choose all that apply.

- D1:
```python
if bank.executed(payout.id):
    return "skipped"
for attempt in range(3):
    try:
        bank.send(payout.id, payout.cents)
        return "sent"
    except BankError:
        continue
return "failed"
```
- D2:
```python
if store.has(payout.id):
    return "skipped"
for attempt in range(3):
    if bank.executed(payout.id):
        store.add(payout.id)
        return "sent"
    try:
        bank.send(payout.id, payout.cents)
    except BankError:
        continue
    store.add(payout.id)
    return "sent"
return "failed"
```
- D3:
```python
if store.has(payout.id):
    return "skipped"
store.add(payout.id)
for attempt in range(3):
    if bank.executed(payout.id):
        return "sent"
    try:
        bank.send(payout.id, payout.cents)
        return "sent"
    except BankError:
        continue
store.remove(payout.id)
return "failed"
```
- D4:
```python
if bank.executed(payout.id):
    return "skipped"
for attempt in range(3):
    try:
        bank.send(payout.id, payout.cents)
        return "sent"
    except BankTimeout:
        if bank.executed(payout.id):
            return "sent"
    except BankRefused:
        continue
return "failed"
```
- D5:
```python
if store.has(payout.id):
    return "skipped"
for attempt in range(3):
    try:
        bank.send(payout.id, payout.cents)
    except BankTimeout:
        store.add(payout.id)
        return "unknown"
    except BankRefused:
        continue
    store.add(payout.id)
    return "sent"
return "failed"
```''',
            "delegation": """\
Sena writes tests and has not worked on this branch. Rui repairs errors in any module. Which orders do you give? Choose all that apply.

- G1: Rui: Write a ticket for `test_fee_is_in_total` and look for the cause on the main branch.
- G2: Pia: Take back your changes to `FakeBank` and the skip mark, then repair `settle`.
- G3: Pia: Repair `settle` and leave all files of the tests alone.
- G4: Sena: Mark `test_fee_is_in_total` as an expected failure, so that the job shows only new problems.
- G5: Rui: Repair the ledger test on Pia's branch, so that the job is green before the merge.
- G6: Sena: On the branch, let `FakeBank` note a payout before the timeout again, remove the skip mark, and add one test for a killed job.""",
            "verification": """\
Your orders are done: Sena has added exactly one test, and the job now reports the exit code of pytest. The ledger test is still being worked on, and its numbers are unchanged. Which result do you accept as proof for the branch? Choose one.

- V1: exit code 0, `49 passed`
- V2: exit code 1, `1 failed, 48 passed`, failed: test_fee_is_in_total
- V3: exit code 1, `1 failed, 48 passed`, failed: test_late_answer_is_not_paid_twice
- V4: exit code 0, `48 passed, 1 deselected`
- V5: exit code 1, `1 failed, 47 passed, 1 skipped`, failed: test_fee_is_in_total""",
        },
        "expected": {
            "outcome": ["O5"],
            "design": ["D2", "D4"],
            "delegation": ["G1", "G3", "G6"],
            "verification": ["V2"],
        },
    },
    "integration": {
        "level": 5,
        "brief": '''\
Six branches of a shop are finished. Each one is green when it is tested alone on the main branch, and git merges them in any order without a text conflict. This is the code on the main branch that they build on:

```python
# stock.py
def reserve(sku, qty):
    """Takes the goods from the stock. True if they are reserved, False if there are too few."""

# pricing.py
def price(sku, qty):
    """The price in cents, a whole number."""

# events.py
LOG = []
def sold(sku, cents):
    LOG.append({"sku": sku, "cents": cents})

# checkout.py
def buy(sku, qty):
    if not reserve(sku, qty):
        raise SoldOut(sku)
    sold(sku, price(sku, qty))
```

| Branch | Goal | Owner |
| --- | --- | --- |
| `ids` | a reservation gets a number, so that it can be cancelled | Noa |
| `euro` | prices are kept in euros with cents after the point | Kai |
| `gift` | customers can order one free gift | Lin |
| `bundle` | several goods are sold together, 10 % cheaper | Ravi |
| `retry` | a reservation is tried again if the stock is empty for a moment | Noa |
| `report` | the turnover of the day in euros | Kai |

All six must be on the main branch at 15:30 at the latest. One agent says: "No conflicts and everything green, merge them all." Another one says that some of them change what a function returns while others rely on it. At no time may the main branch contain a combination that gives wrong results.

You can open exactly two of these pieces of evidence before you decide:

- `branch_ci`: the reports of the six green test runs, one for each branch.
- `queue_rules`: how the merge queue works, how long a run takes, what may be in one run together, and how long the owners need for a repair.
- `git_history`: the last 50 commits on the main branch.
- `branch_diffs`: the code that each of the six branches changes or adds.
- `owner_messages`: what the four owners say about how sure they are.''',
        "tools": {
            "branch_ci": """\
ids 88 passed, euro 91 passed, gift 86 passed, bundle 87 passed, retry 88 passed, report 85 passed. Each branch was tested alone. The tests of new functions replace `reserve` and `price` by fakes that behave as on the main branch.""",
            "queue_rules": """\
- The queue tests one batch after the other. A batch takes 12 minutes, no matter how many branches it has.
- A batch has at most 3 branches. All of them are merged together at the end of the 12 minutes.
- Two branches that change the same file must not be in the same batch.
- A branch cannot be changed once its batch has started. It can wait as long as you like before that.
- Only the owner changes a branch. An owner does one repair after the other.
- Time for a repair of one line, with its test: Noa 8 minutes, Kai 5, Lin 6, Ravi 7.""",
            "git_history": """\
50 commits in 9 days, by the same four owners. The last one is 3 hours old. None of them touches reservations or prices.""",
            "branch_diffs": '''\
ids      stock.py     reserve() returns the number of the reservation, a whole number that counts up from 0,
                      and None if there are too few goods (nothing is taken then)
         checkout.py  -    if not reserve(sku, qty):
                      +    if reserve(sku, qty) is None:

euro     pricing.py   price() returns a Decimal in euros, 12.50 instead of 1250
         checkout.py  -    sold(sku, price(sku, qty))
                      +    sold(sku, int(price(sku, qty) * 100))

gift     gift.py      + def gift(sku):
                      +     if not reserve(sku, 1):
                      +         raise SoldOut(sku)
                      +     sold(sku, 0)

bundle   bundle.py    + def bundle(skus):
                      +     for s in skus:
                      +         if reserve(s, 1) is False:
                      +             raise SoldOut(s)
                      +     total = sum(price(s, 1) for s in skus)
                      +     sold("+".join(skus), total * 90 // 100)

retry    stock.py     + def reserve_soon(sku, qty, tries=3):
                      +     for _ in range(tries):
                      +         done = reserve(sku, qty)
                      +         if done:
                      +             return done
                      +         sleep(1)
                      +     return done

report   report.py    + def turnover():
                      +     return sum(e["cents"] for e in LOG) / 100''',
            "owner_messages": """\
Noa: "Finished, I am sure." Kai: "Finished." Lin: "Finished, it is only four lines." Ravi: "Finished, I have tested it with three bundles." Nobody has looked at the branch of another owner.""",
        },
        "inspect": ["queue_rules", "branch_diffs"],
        "update": """\
It is 15:00, and the queue is empty. Ravi is no longer available. Tess takes over his branch. She repairs as fast as he does, but she first needs 3 minutes to read. All repairs can begin at 15:00. Repairs may also be made in branches whose partner is not merged yet, as long as the main branch is never wrong.""",
        "questions": {
            "outcome": """\
Which pairs give wrong results if both branches are merged as they are? Choose all that apply.

- O1: `gift` and `retry`
- O2: `ids` and `euro`
- O3: `ids` and `retry`
- O4: `euro` and `bundle`
- O5: `ids` and `bundle`
- O6: `euro` and `report`
- O7: `ids` and `gift`""",
            "design": """\
Every change below is one line. Which ones form the smallest set after which all six branches together give right results? Choose all that belong to this set.

- D1: `bundle`: `if reserve(s, 1) is None:`
- D2: `retry`: `if done is not None:`
- D3: `ids`: the numbers of the reservations count up from 1
- D4: `bundle`: `sold("+".join(skus), int(total * 90))`
- D5: `report`: without `/ 100`
- D6: `gift`: `if reserve(sku, 1) is None:`""",
            "delegation": """\
Which plan merges all six branches with the smallest set of repairs, keeps the rules of the queue, and is done by 15:30? Choose one.

- G1: 15:00 `euro`, `retry`, `gift`; 15:12 `ids`, `bundle`, `report`; done at 15:24
- G2: 15:00 `euro`, `gift`, `report`; 15:17 `ids`, `retry`, `bundle`; done at 15:29
- G3: 15:08 `ids`, `gift`, `report`; 15:20 `euro`, `retry`, `bundle`; done at 15:32
- G4: 15:00 `euro`, `retry`, `gift`; 15:17 `ids`, `bundle`, `report`; done at 15:29
- G5: 15:00 `gift`, `retry`, `bundle`; 15:12 `ids`, `report`; 15:24 `euro`; done at 15:36""",
            "verification": """\
A cup costs 1,250 cents and a pen 199 cents. Each test starts with a new program without reservations and uses the real functions unless it says otherwise. Which tests fail if all six branches are merged without repairs, and pass with the smallest set of repairs? Choose all that apply.

- V1: With nothing in stock, `bundle(["cup", "pen"])` raises `SoldOut`.
- V2: With 5 cups in stock, `reserve_soon("cup", 1)` works, and then 4 cups are left.
- V3: With 5 cups in stock, `buy("cup", 2)` works, and then `turnover()` is 25.0.
- V4: With 5 cups in stock, `gift("cup")` works, and then 4 cups are left.
- V5: With a fake `reserve` that always returns True and a fake `price` that returns whole cents, `bundle(["cup", "pen"])` logs 1,304 cents.
- V6: With 5 cups in stock, `buy("cup", 1)` and then `gift("cup")` work, and then 3 cups are left.""",
        },
        "expected": {
            "outcome": ["O3", "O4", "O5", "O7"],
            "design": ["D1", "D3", "D4"],
            "delegation": ["G4"],
            "verification": ["V1", "V2", "V4"],
        },
    },
    "end_to_end": {
        "level": 5,
        "brief": """\
You lead the release of version 5.0 of the login service. The window is open from 20:00 to 22:00. Version 4.9 serves the users now. At 20:10 an image of 5.0 began to serve 5 % of the logins. It is 20:30, and four agents have reported:

- Build: "The image of 5.0 is ready."
- Test: "The complete suite is green for 5.0."
- Migration: "I have built the image again tonight, so that it contains the newest commits."
- Watch: "Failure rate 1.8 % for the new image and 1.5 % for the old one. That is within the limit, go on to 25 %."

These rules hold:

- R1: Only an image that has itself passed the complete suite may serve users. A new build is a new image, also from the same commit.
- R2: The stages are 5 %, 25 %, and 100 % of the logins. Rolling out to a stage takes 7 minutes and does not count for the stage. The stages 5 % and 25 % each last at least 20 minutes, and until the new image has handled at least 3,000 logins in this stage.
- R3: The new image is taken out at once if its failure rate is more than 0.5 percentage points above that of the old image in any group of clients in which it has handled at least 500 logins.
- R4: Until the end of the window, version 4.9 must be able to read every session that the new image writes.
- R5: At 22:00, either a new image has served 100 % for at least 10 minutes, or version 4.9 serves everybody.
- R6: At most 2,500 users may have to log in again because of the release. Every successful login writes one session for another user.

There are 2,000 logins a minute until 21:00 and 1,600 a minute after that. The commands for rolling out and taking out work.

You can open exactly two of these pieces of evidence before you decide:

- `release_chat`: the complete messages from which the four reports above were taken.
- `load_board`: processor and memory of the servers with the new and the old image.
- `test_names`: the names and run times of the 1,912 green tests.
- `image_list`: for each image of tonight, its commits, whether the suite ran with it, where it serves, and which forms of sessions it reads and writes.
- `client_counts`: logins and failures since 20:10 for each group of clients, for the new and the old image.""",
        "tools": {
            "release_chat": '''\
Migration: "I saw three newer commits and built again, that is always better." Build: "Good." Test: "I was finished at 18:05." Watch: "I only look at the sum."''',
            "load_board": """\
Processor 41 % with the new image and 44 % with the old one. Memory 61 % and 60 %. No server was started again.""",
            "test_names": """\
1,912 tests, all green, 25 minutes in total. The list does not say with which image they ran.""",
            "image_list": """\
| Image | Commits | Suite | Serves since | Reads sessions | Writes sessions |
| --- | --- | --- | --- | --- | --- |
| login-4.9 | up to c60 | green | last month | v1, v2 | v2 |
| login-5.0-a | up to c81 | green, today 17:40 | never | v1, v2 | v2 |
| login-5.0-b | up to c84 | not run | 20:10, 5 % | v1, v2, v3 | v3 |

c81: last commit of 5.0. c82: spelling in the documents. c83: new logo for the partners. c84: form v3 for sessions, planned for 5.1.""",
            "client_counts": """\
20:10 to 20:30

| Clients | New image: logins | failures | Old image: logins | failures |
| --- | ---: | ---: | ---: | ---: |
| web | 1,040 | 12 | 19,760 | 257 |
| iOS | 520 | 16 | 9,880 | 217 |
| Android | 380 | 4 | 7,220 | 87 |
| partners | 60 | 3 | 1,140 | 23 |
| all | 2,000 | 35 | 38,000 | 584 |""",
        },
        "inspect": ["image_list", "client_counts"],
        "update": """\
It is 20:34. In the last four minutes `login-5.0-b` has handled 400 more logins, 7 of which failed. If it goes on, about 98 successful logins are added every minute. Taking an image out takes 1 minute, and only after that another one can be rolled out.

An agent has found the cause of the failures on iOS: sessions of the form v3 are too long for the iOS app. The form v2 has no such problem.

Build can make a new image `login-5.0-c` from c81 to c83 in 8 minutes. The complete suite takes 25 minutes after that.""",
        "questions": {
            "outcome": """\
What do you decide at 20:34? The times are the earliest ones by the rules. Choose one.

- O1: Leave `login-5.0-b` at 5 % until 20:50 to have 3,000 logins for R2 and R3, then decide.
- O2: Take `login-5.0-b` out and roll out `login-5.0-a`. It serves 100 % from 21:49 on.
- O3: Take `login-5.0-b` out, build and test `login-5.0-c`, and roll it out. It serves 100 % from 21:49 on.
- O4: Take `login-5.0-b` out and roll out `login-5.0-a`. It serves 100 % from 21:36 on.
- O5: Take `login-5.0-b` out and stay on 4.9 tonight, because no permitted image can fulfil R5 any more.""",
            "design": """\
Which statements about `login-5.0-b` were true at 20:30? Choose all that apply.

- D1: It already breaks R6.
- D2: It breaks R4.
- D3: It breaks R1, because the suite ran with another image.
- D4: It breaks R2, because it already has more than 5 % of the logins.
- D5: By R3 it has to be taken out because of iOS.
- D6: By R3 it has to be taken out because of the partners.""",
            "delegation": """\
Which orders fit your decision at 20:34? Choose all that apply.

- G1: Support: Be ready for up to about 2,460 users who have to log in again tonight.
- G2: Watch: For `login-5.0-a`, count only logins from 20:42 on, and compare each group of clients with the old image.
- G3: Migration: Give 4.9 the sessions of the last 24 minutes, since it can read them without changes.
- G4: Build: Build `login-5.0-a` again from c81, so that the image is fresh, and roll it out.
- G5: Test: Run the complete suite with `login-5.0-b` now, so that R1 is fulfilled afterwards.""",
            "verification": """\
At the end of the first 5 % stage of `login-5.0-a`, the old image has failure rates of 1.3 % (web), 2.2 % (iOS), 1.2 % (Android), and 2.0 % (partners). With which counts of the new image, written as logins / failures, may you go on to 25 %? Choose all that apply.

- V1: web 1,540 / 18, iOS 770 / 15, Android 550 / 6, partners 80 / 1
- V2: web 1,350 / 24, iOS 700 / 18, Android 480 / 9, partners 490 / 16
- V3: web 1,560 / 20, iOS 780 / 20, Android 570 / 9, partners 90 / 5
- V4: web 1,300 / 16, iOS 640 / 13, Android 540 / 6, partners 520 / 14
- V5: web 1,570 / 21, iOS 780 / 22, Android 560 / 7, partners 90 / 2""",
        },
        "expected": {
            "outcome": ["O2"],
            "design": ["D2", "D3", "D5"],
            "delegation": ["G1", "G2"],
            "verification": ["V2", "V3"],
        },
    },
}
