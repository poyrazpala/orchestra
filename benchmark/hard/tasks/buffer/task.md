Write the file `buffer.py` with the class `Buffer`, a text buffer for the letters a, b, c and d.

`Buffer(text="")` starts with a text. Positions count from 0, and `low, high` means low <= position < high.

- insert(at, text) puts a text in front of position `at`, or at the end if `at` is the size.
- delete(low, high) removes a part.
- copy(low, high, at) inserts a copy of a part in front of position `at`, which may lie inside the part.
- move(low, high, at) takes a part out and puts it back in front of the letter that is at position `at` now, or at the end if `at` is the size. ValueError if low < at < high; with `at` equal to low or high nothing changes.
- reverse(low, high) turns the order of a part around.
- swap(x, y, low, high) turns every x into y and every y into x in a part.
- undo() takes back the last change that is not taken back yet, redo() brings back the change that was taken back last. Both return True, or False if there is nothing to do. A new change makes redo() impossible. A call that raises an error, or whose part or text is empty, is no change. All other calls are one, even if the text stays the same.
- size() is the number of letters. read(low, high) returns a part as a text. count(x, low, high) is how often a letter is in a part. find(x, start) is the position of the first x at `start` or later, or None.
- ValueError if a position is below 0 or above the size, if low > high, or for a letter other than a, b, c and d. `at`, `low`, `high` and `start` may all be equal to the size.

The text can become far too long for the memory: after 80 copies of the whole text it has more than 10^24 letters. Every call still has to be fast. The tests make some thousand calls on texts of up to 10^30 letters, which were made by copying, turning around and swapping parts again and again, and all of them together must be done within a few seconds. `read` is only called for short parts there. Old versions must stay available for `undo`, and there may be some thousand of them.
