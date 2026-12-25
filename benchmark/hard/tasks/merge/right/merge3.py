import copy

MISSING = object()


def same(a, b):
    if a is MISSING or b is MISSING:
        return a is b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def keyed(value):
    if not isinstance(value, list):
        return False
    if not all(isinstance(item, dict) and isinstance(item.get("id"), str) for item in value):
        return False
    return len({item["id"] for item in value}) == len(value)


def merge3(base, ours, theirs):
    conflicts = []

    def merge_all(base, ours, theirs, path_of):
        merged = {}
        for key in [*ours, *(key for key in theirs if key not in ours)]:
            sides = (side.get(key, MISSING) for side in (base, ours, theirs))
            value = merge(*sides, path_of(key))
            if value is not MISSING:
                merged[key] = value
        return merged

    def merge(base, ours, theirs, path):
        if same(ours, theirs):
            return ours
        if same(base, ours):
            return theirs
        if same(base, theirs):
            return ours
        if isinstance(ours, dict) and isinstance(theirs, dict):
            base = base if isinstance(base, dict) else {}
            return merge_all(
                base, ours, theirs, lambda key: f"{path}/{key.replace('~', '~0').replace('/', '~1')}"
            )
        if keyed(ours) and keyed(theirs):
            base = base if keyed(base) else []
            base, ours, theirs = ({item["id"]: item for item in side} for side in (base, ours, theirs))
            merged = merge_all(base, ours, theirs, lambda key: f"{path}[{key}]")
            order, before = [key for key in ours if key in merged], None
            for key in theirs:
                if key in merged and key not in ours:
                    order.insert(0 if before is None else order.index(before) + 1, key)
                if key in merged:
                    before = key
            return [merged[key] for key in order]
        kind = "delete/edit" if ours is MISSING else "edit/delete" if theirs is MISSING else "edit/edit"
        conflicts.append({"path": path, "kind": kind})
        return theirs if ours is MISSING else ours

    merged = copy.deepcopy(merge(base, ours, theirs, ""))
    return merged, sorted(conflicts, key=lambda conflict: conflict["path"])
