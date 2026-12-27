"""Check the paired and block data, then print per-input and aggregate results."""
import csv
import math
import pathlib
import statistics as stats
import sys

root = pathlib.Path(sys.argv[1])

def read(name):
    with (root / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

samples = read("samples.csv")
blocks = read("blocks.csv")
methods = ["serial", "candidate"]
assert len(samples) == 640 and len(blocks) == 20
seen = set()
for a, b in zip(samples[::2], samples[1::2]):
    key = (int(a["round"]), int(a["query_id"]))
    assert key == (int(b["round"]), int(b["query_id"])) and key not in seen
    seen.add(key)
    assert {a["method"], b["method"]} == set(methods)
    assert a["equal_paths_and_order"] == b["equal_paths_and_order"] == "true"
    assert a["count"] == b["count"]
assert seen == {(r, q) for r in range(1, 41) for q in range(1, 9)}
print("320 ordered pairs matched,", sum(int(a["count"]) > 0 for a in samples[::2]), "nonempty")
print("input   serial ms (p50, p95)  candidate ms (p50, p95)  p50 and p95 reduction")
for qid in [*range(1, 9), 0]:
    results = []
    for method in methods:
        ns = sorted(int(r["elapsed_ns"]) for r in samples
                    if r["method"] == method and (not qid or int(r["query_id"]) == qid))
        results.extend([stats.median(ns) / 1e6, ns[math.ceil(.95 * len(ns)) - 1] / 1e6])
    a, b, c, d = results
    print(f"{qid or 'all'!s:6} {a:9.4f} {b:9.4f} {c:13.4f} {d:9.4f}  {1-c/a:9.2%} {1-d/b:9.2%}")
for method in methods:
    group = [r for r in blocks if r["method"] == method]
    assert len(group) == 10 and all(int(r["queries"]) == 40 for r in group)
    cpu = [stats.mean(float(r[t + "_cpu_ms_per_query"]) for r in group) for t in ("client", "rs")]
    ws = [stats.median(float(r[t + "_ws_mib"]) for r in group) for t in ("client", "rs")]
    print(method, "CPU ms (client, services, total)", *cpu, sum(cpu), "median MiB (client, services)", *ws)
