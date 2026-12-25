class Limiter:
    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.calls, self.latest = {}, {}

    def _enter(self, key, now, cost):
        if cost < 0 or cost > self.limit:
            raise ValueError("cost")
        now = max(now, self.latest.get(key, now))
        self.latest[key] = now
        self.calls[key] = [(t, c) for t, c in self.calls.get(key, []) if now - t < self.window]
        return now

    def allow(self, key, now, cost=1):
        now = self._enter(key, now, cost)
        if sum(c for _, c in self.calls[key]) + cost > self.limit:
            return False
        if cost:
            self.calls[key].append((now, cost))
        return True

    def wait(self, key, now, cost=1):
        now = self._enter(key, now, cost)
        total = sum(c for _, c in self.calls[key])
        for t, c in self.calls[key]:
            if total + cost <= self.limit:
                break
            total -= c
            last = t
        else:
            if not self.calls[key] or total + cost > self.limit:
                return 0
        if total == sum(c for _, c in self.calls[key]):
            return 0
        return last + self.window - now

    def used(self, key):
        return sum(c for _, c in self.calls.get(key, []))

    def reset(self, key):
        self.calls[key] = []
