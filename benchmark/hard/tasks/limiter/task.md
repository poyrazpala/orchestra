A program `limiter.py` contains the class `Limiter(limit, window)`.

- `allow(key, now, cost=1)` returns True and records the call if the recorded costs of this key inside the window, plus `cost`, are not more than `limit`. Otherwise it returns False and records nothing.
- A call recorded at time t is inside the window at `now` while `now - t < window`.
- Keys do not influence each other.
- `now` can go backwards. Each key remembers the latest `now` that it has seen, in `allow` or `wait`, refused calls included, and an earlier `now` counts as that latest one.
- `wait(key, now, cost=1)` returns how long after `now` a call with this cost would be allowed for the first time if no other call comes in between, 0 if it is allowed at once. It records nothing. If `now` is earlier than the latest one, the time is still measured from the latest one.
- `cost` 0 is always allowed and never recorded. ValueError if `cost` is negative or greater than `limit`, in `allow` and in `wait`; such a call changes nothing, not even the latest `now`.
- `used(key)` returns the recorded costs inside the window at the latest `now` of the key, 0 for a key never seen.
- `reset(key)` forgets the recorded calls of the key, but not its latest `now`.
