class RangeMap:
    def __init__(self):
        self._parts = []  # sorted (low, high, value) that do not touch if the value is the same

    @staticmethod
    def _check(low, high):
        if low is not None and high is not None and low > high:
            raise ValueError("low > high")

    def _put(self, low, high, new):
        """Replace everything from low to high with the parts `new`."""
        parts = []
        for a, b, value in self._parts:
            if a < low:
                parts.append((a, min(b, low), value))
            if b > high:
                parts.append((max(a, high), b, value))
        self._parts = []
        for a, b, value in sorted(parts + new):
            if self._parts and self._parts[-1][1] == a and self._parts[-1][2] == value:
                self._parts[-1] = (self._parts[-1][0], b, value)
            else:
                self._parts.append((a, b, value))

    def _gaps(self, low, high):
        gaps, at = [], low
        for a, b, _ in self.ranges(low, high):
            if a > at:
                gaps.append((at, a))
            at = b
        if at < high:
            gaps.append((at, high))
        return gaps

    def set(self, low, high, value):
        self._check(low, high)
        if low < high:
            self._put(low, high, [(low, high, value)])

    def clear(self, low, high):
        self._check(low, high)
        if low < high:
            self._put(low, high, [])

    def fill(self, low, high, value):
        self._check(low, high)
        for a, b in self._gaps(low, high):
            self._put(a, b, [(a, b, value)])

    def add(self, low, high, amount):
        self._check(low, high)
        if low < high:
            self._put(low, high, [(a, b, value + amount) for a, b, value in self.ranges(low, high)])

    def get(self, n):
        return next((value for a, b, value in self._parts if a <= n < b), None)

    def ranges(self, low=None, high=None):
        self._check(low, high)
        found = []
        for a, b, value in self._parts:
            a = a if low is None else max(a, low)
            b = b if high is None else min(b, high)
            if a < b:
                found.append((a, b, value))
        return found

    def total(self, low, high):
        self._check(low, high)
        return sum((b - a) * value for a, b, value in self.ranges(low, high))

    def find(self, value, start):
        return next((max(a, start) for a, b, known in self._parts if known == value and b > start), None)

    def gap(self, low, high):
        self._check(low, high)
        return max(self._gaps(low, high), key=lambda gap: gap[1] - gap[0], default=None)
