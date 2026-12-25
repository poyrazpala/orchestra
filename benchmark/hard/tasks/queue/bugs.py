"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    (
        "jobqueue.py",
        ("return min(self.max_delay, self.base_delay * 2 ** (attempt - 1))"),
        ("return min(self.max_delay, self.base_delay * 2 ** attempt)"),
    ),
    (
        "jobqueue.py",
        (
            "            if job.not_before is not None and now < job.not_before:\n"
            "                continue\n"
        ),
        ("            if job.not_before is not None and now < job.not_before:\n" "                break\n"),
    ),
    (
        "jobqueue.py",
        ('job.state == "running" and now >= job.lease_end'),
        ('job.state == "running" and now > job.lease_end'),
    ),
    (
        "jobqueue.py",
        ('            job.state = "waiting"\n' "            job.not_before = not_before\n"),
        (
            '            job.state = "waiting"\n'
            "            job.not_before = not_before or job.not_before\n"
            "            job.order = self._next_order\n"
            "            self._next_order += 1\n"
        ),
    ),
    (
        "jobqueue.py",
        (
            '            if other.state != "dead" and job.job_id in other.needs:\n'
            "                self._bury(other)\n"
        ),
        (
            '            if other.state != "dead" and job.job_id in other.needs:\n'
            '                other.state = "dead"\n'
        ),
    ),
    (
        "jobqueue.py",
        ('job.state != "running" or job.worker != worker:'),
        ('job.state != "running":'),
    ),
    (
        "jobqueue.py",
        (
            "        job = Job(job_id, priority, needs, self._next_order)\n"
            "        self._next_order += 1\n"
            "        self._jobs[job_id] = job\n"
            '        if any(self._state(need) == "dead" for need in job.needs):\n'
            "            self._bury(job)\n"
        ),
        (
            "        job = Job(job_id, priority, needs, self._next_order)\n"
            "        self._next_order += 1\n"
            "        self._jobs[job_id] = job\n"
            '        if any(self._state(need) == "dead" for need in job.needs):\n'
            '            job.state = "dead"\n'
        ),
    ),
    (
        "jobqueue.py",
        ("        job.lease_end = max(job.lease_end, now + lease)\n"),
        ("        job.lease_end += lease\n"),
    ),
    (
        "jobqueue.py",
        (
            "        if self._reaches(needs, job_id):\n"
            '            raise ValueError(f"{job_id} would need itself")\n'
        ),
        (
            "        if any(self._reaches(self._jobs[need].needs, job_id) for need in needs if need in self._jobs):\n"
            '            raise ValueError(f"{job_id} would need itself")\n'
        ),
    ),
]
