Write the file `shop.py` with the function `plan(jobs)`. It plans which worker does which job at which time, so that the last job is finished as early as possible.

`jobs` is a dict from the name of a job to a tuple `(needs, options)`. `needs` is a tuple with the names of other jobs. `options` is a dict from the name of a worker to the whole number of minutes that this worker takes for the job. The function returns a dict from the name of every job to a tuple `(worker, start)`, where start is a whole number of minutes from 0.

1. Every job is done once, without a break, by one worker from its options.
2. A worker does one job at a time. The next one may start in the minute in which the one before ends.
3. A job starts when all jobs that it needs are finished, or later. If a needed job was done by another worker, there must be at least 2 minutes between the end of the needed job and the start of this one.
4. There are never circles in the needs. In the dict, a job comes after all jobs that it needs.

The function is tested with 6 cases. They have 30 to 100 jobs, 4 to 8 workers, 2 to 4 options and up to 2 needs for each job. A call must return within 8 seconds on an ordinary laptop, in one process and one thread. A later answer counts as none, so stop in time. For every case your program gets points for a plan that keeps the rules, and more points if the last job ends at most 15 %, 5 % and 1.5 % later than in the best plan that is known. A simple rule such as "always take the next job that is ready" misses most of these points. A good search that uses the whole time reaches nearly all of them.
