"""Validate partitions and compare repeated live observations. No reimplementation of pick_pin."""
from collections import Counter, defaultdict
from itertools import combinations


def shape(entries):
    return sorted((b["monitor"], -1 if b["pin"] is None else b["pin"],
                   tuple(sorted(b["members"]))) for b in entries)


def partition(row, meta):
    n = row["count"]
    all_buttons, per = row["all"], row["per"]
    faults = set()
    for label, buttons in (("all", all_buttons), ("per", per)):
        members = [w for b in buttons for w in b["members"]]
        if sorted(members) != list(range(n)):
            faults.add("missing-or-duplicate-" + label)
    if faults:
        return faults
    expected = []
    for b in all_buttons:
        if b["monitor"] != "main" or (b["pin"] is None and not b["members"]):
            faults.add("unexpected-loose-button")
        groups = defaultdict(list)
        if b["pin"] is not None:
            groups["main"] = []
        for w in b["members"]:
            groups[meta[w]["monitor"]].append(w)
        expected.extend(dict(monitor=m, pin=b["pin"], members=ws) for m, ws in groups.items())
    if shape(per) != shape(expected):
        faults.add("monitor-partition")
    if [b["monitor"] == "main" for b in per] != [i < row["primary"] - 1 for i in range(len(per))]:
        faults.add("primary-boundary")
    pins = row["pins"]
    if Counter(b["pin"] for b in all_buttons if b["pin"] is not None) != Counter(range(len(pins))):
        faults.add("pin-slot-count")
    index = {w: j for j, b in enumerate(all_buttons) for w in b["members"]}
    if row["mode"] == "split":
        if len(set(index.values())) != n:
            faults.add("never-combine")
        if not any(b["members"] and b["pin"] == 0 for b in all_buttons):
            faults.add("idle-split-pin")
        return faults
    for grouped in all_buttons:
        if len(grouped["members"]) < 2:
            continue
        for single in all_buttons:
            if len(single["members"]) == 1:
                w = single["members"][0]
                if any((meta[w]["exe"], meta[w]["id"]) == (meta[v]["exe"], meta[v]["id"])
                       for v in grouped["members"]):
                    faults.add("4175-group-plus-single")
    for a, b in combinations(range(n), 2):
        x, y = meta[a], meta[b]
        equal = (x["exe"], x["id"]) == (y["exe"], y["id"])
        together = index[a] == index[b]
        if equal and not together:
            faults.add("same-key-split")
        if not equal and together:
            if row["mode"] == "none" or (x["id"] and y["id"] and x["id"] != y["id"]):
                faults.add("distinct-keys-merged")
    for w, x in enumerate(meta[:n]):
        matches = [i for i, p in enumerate(pins) if x["id"] and p["id"] == x["id"]]
        if len(matches) == 1 and all_buttons[index[w]]["pin"] != matches[0]:
            faults.add("exact-pin-missed")
    if row["mode"] == "generic" and not any(b["pin"] == 0 and b["members"] for b in all_buttons):
        faults.add("idle-generic-pin")
    return faults


def inspect(frame, roles, links=0):
    meta = frame["meta"]
    if len(meta) != len(roles) or len(roles) < 2 or not all(x["exe"] and x["monitor"] for x in meta):
        raise ValueError("invalid set of windows")
    modes = ["none", "generic", "split"]
    if meta[0]["id"]:
        modes.append("exact")
    if links:
        modes.append("links")
    want = Counter((m, n, r) for m in modes for n in range(2, len(roles)+1) for r in (True, False))
    if Counter((r["mode"], r["count"], r["reverse"]) for r in frame["rows"]) != want:
        raise ValueError("incomplete matrix")
    fail, review = set(), set()
    if sorted(frame["source"]) != list(range(len(meta))):
        return ["discovery-missing-or-duplicate"], ["check-visibility-and-HWND"]
    for name, x in zip(roles, meta):
        if x["direct"] and x["id"] != x["direct"]:
            fail.add("explicit-id-overridden/" + name)
        if x["exe"] != meta[0]["exe"]:
            review.add("different-binary/" + name)
        if name.startswith("A") and x["id"] != meta[0]["id"]:
            review.add("same-profile-different-id/" + name)
        if name in ("B", "P"):
            for j, other in enumerate(meta):
                if roles[j] != name and (not other["id"] or not x["id"] or x["id"] == other["id"]):
                    review.add("identity-not-distinct/" + name + "/" + roles[j])
    if not meta[0]["id"]:
        review.add("no-effective-id-A")
    for r in frame["rows"]:
        mode = r["mode"]
        if len(r["pins"]) != {"links":links, "none":0}.get(mode, 1):
            raise ValueError("missing pin observations")
        if mode == "links":
            if any(p["document"] for p in r["pins"]):
                review.add("document-pin-excluded")
                continue
            for j, p in enumerate(r["pins"]):
                ref = meta[0 if j == 0 else roles.index("P")]
                if not p["target"] or (p["id"] and p["id"] != ref["id"]) or (
                        not p["id"] and (p["target"] != ref["exe"] or j == 1)):
                    review.add("check-link-identity/" + str(j))
            if len({p["id"] for p in r["pins"]}) < links:
                review.add("ambiguous-shortcuts")
        label = f"{mode}/{r['count']}/" + ("reverse" if r["reverse"] else "normal")
        fail.update(label + "/" + fault for fault in partition(r, meta))
        for b in r["all"]:
            ids = {meta[w]["id"] for w in b["members"]}
            if len(ids) > 1 and "" in ids:
                review.add("mixed-empty-id/" + mode)
        if mode == "links" and links == 1 and not r["pins"][0]["id"] and (
                r["pins"][0]["target"] == meta[0]["exe"]) and not any(
                    b["pin"] == 0 and b["members"] for b in r["all"]):
            fail.add(label + "/idle-real-pin")
    return sorted(fail), sorted(review)


