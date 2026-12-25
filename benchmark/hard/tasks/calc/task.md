The calculator below gives wrong results. The users reported:

- "`2 ** 3 ** 2` gives 64."
- "`5 % -3` gives -2."
- "`x * 0` gives 0 even when x does not exist. It should be an error."

The docstrings and comments describe the right behaviour, and the operators otherwise work as in Python. There are more bugs than these three reports show, in all four files. Find and fix all of them. Keep the caching and the optimiser: do not remove them, repair them. Keep the interface `calculate(text, names=None, strict=True)` and `CalcError`.
