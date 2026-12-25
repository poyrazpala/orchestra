"""A job queue in memory with priorities, leases, retries and dependencies.

Rules:
- claim() gives out the waiting job with the highest priority whose needs are all done and whose
  delay is over. Jobs with equal priority go out in the order in which they were added, also after
  a retry. A job that cannot go out yet never holds up the others.
- A claimed job belongs to its worker until `now` reaches the end of the lease. From that moment on
  the worker has lost it, and the job waits again without a delay. Only the worker that holds a job
  can extend, complete or fail it; for others these calls return False and change nothing.
- extend() moves the end of the lease to `now` + `lease`, but never to an earlier time than it has.
- Every claim is one attempt. A job that fails, or whose lease ends, at its last attempt is dead.
- After failed attempt n the job waits base_delay * 2 ** (n - 1), at most max_delay.
- When a job is dead, every job that needs it, directly or through other jobs, is dead too.
  A job that is added later and needs a dead job is dead at once.
- `needs` may name jobs that are added later. add() raises ValueError for an id that exists or for
  a circle of needs. After an error the queue is as it was before.
"""


class Job:
    def __init__(self, job_id, priority, needs, order):
        self.job_id = job_id
        self.priority = priority
        self.needs = tuple(needs)
        self.order = order
        self.state = "waiting"
        self.attempts = 0
        self.not_before = None
        self.worker = None
        self.lease_end = None


class JobQueue:
    def __init__(self, max_attempts=3, base_delay=10, max_delay=300):
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._jobs = {}
        self._next_order = 0

    def add(self, job_id, priority=0, needs=()):
        if job_id in self._jobs:
            raise ValueError(f"{job_id} exists")
        if self._reaches(needs, job_id):
            raise ValueError(f"{job_id} would need itself")
        job = Job(job_id, priority, needs, self._next_order)
        self._next_order += 1
        self._jobs[job_id] = job
        if any(self._state(need) == "dead" for need in job.needs):
            self._bury(job)

    def claim(self, worker, now, lease=60):
        self._end_leases(now)
        for job in sorted(self._jobs.values(), key=lambda job: (-job.priority, job.order)):
            if job.state != "waiting":
                continue
            if job.not_before is not None and now < job.not_before:
                continue
            if any(self._state(need) != "done" for need in job.needs):
                continue
            job.state = "running"
            job.attempts += 1
            job.worker = worker
            job.lease_end = now + lease
            return job.job_id
        return None

    def extend(self, job_id, worker, now, lease=60):
        job = self._held(job_id, worker, now)
        if job is None:
            return False
        job.lease_end = max(job.lease_end, now + lease)
        return True

    def complete(self, job_id, worker, now):
        job = self._held(job_id, worker, now)
        if job is None:
            return False
        job.state = "done"
        job.worker = None
        return True

    def fail(self, job_id, worker, now):
        job = self._held(job_id, worker, now)
        if job is None:
            return False
        self._give_up(job, now + self._delay(job.attempts))
        return True

    def counts(self, now):
        self._end_leases(now)
        counts = {"waiting": 0, "running": 0, "done": 0, "dead": 0}
        for job in self._jobs.values():
            counts[job.state] += 1
        return counts

    def _state(self, job_id):
        job = self._jobs.get(job_id)
        return job.state if job else "unknown"

    def _delay(self, attempt):
        return min(self.max_delay, self.base_delay * 2 ** (attempt - 1))

    def _held(self, job_id, worker, now):
        self._end_leases(now)
        job = self._jobs.get(job_id)
        if job is None or job.state != "running" or job.worker != worker:
            return None
        return job

    def _give_up(self, job, not_before):
        job.worker = None
        job.lease_end = None
        if job.attempts >= self.max_attempts:
            self._bury(job)
        else:
            job.state = "waiting"
            job.not_before = not_before

    def _end_leases(self, now):
        for job in list(self._jobs.values()):
            if job.state == "running" and now >= job.lease_end:
                self._give_up(job, None)

    def _bury(self, job):
        job.state = "dead"
        for other in self._jobs.values():
            if other.state != "dead" and job.job_id in other.needs:
                self._bury(other)

    def _reaches(self, needs, target):
        todo, seen = list(needs), set()
        while todo:
            job_id = todo.pop()
            if job_id == target:
                return True
            if job_id in seen or job_id not in self._jobs:
                continue
            seen.add(job_id)
            todo.extend(self._jobs[job_id].needs)
        return False
