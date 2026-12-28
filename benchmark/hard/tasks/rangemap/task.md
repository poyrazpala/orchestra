A program `rangemap.py` contains the class `RangeMap`. It gives values, which are whole numbers, to whole numbers. A range `low, high` means all n with low <= n < high. At the start no number has a value.

- `set(low, high, value)` gives the value to all numbers of the range and replaces the values that are there. `clear(low, high)` takes the values away.
- `fill(low, high, value)` gives the value only to those numbers of the range that have none.
- `add(low, high, amount)` adds the amount to the values in the range. Numbers without a value stay without one.
- `get(n)` returns the value of n, or None.
- `ranges(low=None, high=None)` returns a sorted list of tuples `(low, high, value)`. Neighbouring numbers with the same value are always together in one tuple, no matter how they got their values. With bounds, the tuples are cut to these bounds; each bound can be given alone.
- `total(low, high)` returns the sum of the values of all numbers in the range, and 0 if there is none.
- `find(value, start)` returns the smallest n >= start that has this value, or None.
- `gap(low, high)` returns the longest run of numbers without a value inside the range as `(low, high)`, cut to the range. Of equally long ones it is the first. It returns None if every number of the range has a value, or if the range is empty.
- A range with low == high is empty: the call changes nothing. All methods with `low` and `high` raise ValueError if low > high, and then change nothing.
