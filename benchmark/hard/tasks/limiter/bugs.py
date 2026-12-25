"""Each entry replaces one place of the right program with a mistake: (file, right text, wrong text)."""

BUGS = [
    (
        "limiter.py",
        ("if now - t < self.window]"),
        ("if now - t <= self.window]"),
    ),
    (
        "limiter.py",
        ("self.calls[key]) + cost > self.limit:\n" "            return False"),
        ("self.calls[key]) + cost >= self.limit:\n" "            return False"),
    ),
    (
        "limiter.py",
        ("self.calls[key]) + cost > self.limit:\n" "            return False"),
        ("self.calls[key]) >= self.limit:\n" "            return False"),
    ),
    (
        "limiter.py",
        ("            return False\n" "        if cost:"),
        ("            self.calls[key].append((now, cost))\n" "            return False\n" "        if cost:"),
    ),
    (
        "limiter.py",
        ("            self.calls[key].append((now, cost))"),
        ("            self.calls[key].append((now, 1))"),
    ),
    (
        "limiter.py",
        ("        now = max(now, self.latest.get(key, now))\n"),
        (""),
    ),
    (
        "limiter.py",
        ("        now = max(now, self.latest.get(key, now))\n" "        self.latest[key] = now\n"),
        ("        now = max(now, self.latest.get(0, now))\n" "        self.latest[0] = now\n"),
    ),
    (
        "limiter.py",
        (
            "        if cost < 0 or cost > self.limit:\n"
            '            raise ValueError("cost")\n'
            "        now = max(now, self.latest.get(key, now))\n"
            "        self.latest[key] = now\n"
        ),
        (
            "        now = max(now, self.latest.get(key, now))\n"
            "        self.latest[key] = now\n"
            "        if cost < 0 or cost > self.limit:\n"
            '            raise ValueError("cost")\n'
        ),
    ),
    (
        "limiter.py",
        ("if cost < 0 or cost > self.limit"),
        ("if cost < 0 or cost >= self.limit"),
    ),
    (
        "limiter.py",
        ("if cost < 0 or cost > self.limit"),
        ("if cost > self.limit"),
    ),
    (
        "limiter.py",
        ("        return last + self.window - now"),
        ("        return self.calls[key][0][0] + self.window - now"),
    ),
    (
        "limiter.py",
        ("        return last + self.window - now"),
        ("        return last + self.window - now + 1"),
    ),
    (
        "limiter.py",
        ("        return last + self.window - now"),
        (
            "        self.calls[key] = [(t, c) for t, c in self.calls[key] if t > last]\n"
            "        return last + self.window - now"
        ),
    ),
    (
        "limiter.py",
        ("        self.calls[key] = []\n"),
        ("        self.calls[key] = []\n" "        self.latest.pop(key, None)\n"),
    ),
    (
        "limiter.py",
        ("        self.calls[key] = []\n"),
        ("        self.calls.clear()\n"),
    ),
    (
        "limiter.py",
        ("    def wait(self, key, now, cost=1):\n" "        now = self._enter(key, now, cost)\n"),
        (
            "    def wait(self, key, now, cost=1):\n"
            "        asked, now = now, self._enter(key, now, cost)\n"
            "        now = min(asked, now)\n"
        ),
    ),
    (
        "limiter.py",
        ("    def wait(self, key, now, cost=1):\n" "        now = self._enter(key, now, cost)\n"),
        (
            "    def wait(self, key, now, cost=1):\n"
            "        before = self.latest.get(key, now), list(self.calls.get(key, []))\n"
            "        now = self._enter(key, now, cost)\n"
            "        self.latest[key] = before[0]\n"
        ),
    ),
    (
        "limiter.py",
        ("            return False\n" "        if cost:"),
        (
            "            self.latest[key] = max((t for t, _ in self.calls[key]), default=now)\n"
            "            return False\n"
            "        if cost:"
        ),
    ),
    (
        "limiter.py",
        ("        return sum(c for _, c in self.calls.get(key, []))\n" "\n" "    def reset"),
        ("        return len(self.calls.get(key, []))\n" "\n" "    def reset"),
    ),
    (
        "limiter.py",
        ("        if cost:\n" "            self.calls[key].append((now, cost))\n" "        return True"),
        ("        self.calls[key].append((now, cost or 1))\n" "        return True"),
    ),
]
