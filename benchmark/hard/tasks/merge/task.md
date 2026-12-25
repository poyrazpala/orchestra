Write the file `merge3.py` with the function `merge3(base, ours, theirs)`. It merges two edited versions of a JSON document and returns `(merged, conflicts)`. The inputs consist of dict, list, str, int, float, bool and None.

Equality: two values are the same if they have the same type and content. So `True` differs from `1`, and `1` differs from `1.0`. The order of dict keys does not matter, the order of list items does.

A value is merged by the first rule that fits. "Missing" is the value of a key or list item that a version does not have.

1. Ours and theirs are the same (also both missing): take ours.
2. Ours is the same as base: take theirs, which may mean that it is removed.
3. Theirs is the same as base: take ours, which may mean that it is removed.
4. Ours and theirs are dicts: merge key by key. If base is not a dict or is missing, every key is missing in base. Keys of the result: first those that ours has, in the order of ours, then the others in the order of theirs.
5. Ours and theirs are keyed lists: merge item by item, matched by id. A list is keyed if every item is a dict with a string under "id" and no id occurs twice; an empty list is keyed. If base is not a keyed list or is missing, every item is missing in base. Order of the result: first the items that ours has and that are in the result, in the order of ours. Then go through theirs from the front: an item that is in the result but not in ours is inserted directly behind the nearest item before it in theirs that is already placed in the result, or at the front if there is none.
6. Otherwise it is a conflict. If one side is missing, the side that is not missing is kept. If both are there, ours is kept.

`conflicts` is a list of dicts `{"path": ..., "kind": ...}`, sorted by path. The kind is "edit/edit" if both sides are there, "delete/edit" if ours is missing, "edit/delete" if theirs is missing. The path of the whole document is "". A dict key adds "/" and the key, in which "~" is written as "~0" and "/" as "~1". A list item adds "[", its id as it is, and "]". Example: "/steps[build]/cmd".

The function changes none of its inputs, and the result shares no dict or list with them.
