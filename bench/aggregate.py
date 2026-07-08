"""Append a Locust run's summary into bench/results/summary.csv.

Locust (with --csv PREFIX) writes PREFIX_stats.csv. This pulls the "Aggregated"
row (total throughput + latency percentiles) and tags it with the config so the
plotter can compare 1/3/5 nodes and base-vs-performant machines.

Usage:
    python bench/aggregate.py --stats bench/results/n3_base_stats.csv \
        --nodes 3 --machine e2-small --label base
"""
import argparse
import csv
import os

RESULTS = os.path.join(os.path.dirname(__file__), "results")
SUMMARY = os.path.join(RESULTS, "summary.csv")
FIELDS = ["label", "nodes", "machine", "throughput_rps", "p50_ms", "p95_ms",
          "p99_ms", "failures_pct", "total_requests"]


def _num(row, *names):
    for n in names:
        if n in row and row[n] not in ("", "N/A"):
            return float(row[n])
    return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", required=True, help="Locust *_stats.csv")
    ap.add_argument("--nodes", type=int, required=True)
    ap.add_argument("--machine", required=True)
    ap.add_argument("--label", default="base")
    args = ap.parse_args()

    with open(args.stats, newline="") as f:
        rows = list(csv.DictReader(f))
    agg = next((r for r in rows if r.get("Name") == "Aggregated"), rows[-1])

    total = _num(agg, "Request Count")
    fails = _num(agg, "Failure Count")
    record = {
        "label": args.label,
        "nodes": args.nodes,
        "machine": args.machine,
        "throughput_rps": round(_num(agg, "Requests/s"), 2),
        "p50_ms": _num(agg, "50%", "Median Response Time"),
        "p95_ms": _num(agg, "95%"),
        "p99_ms": _num(agg, "99%"),
        "failures_pct": round(100 * fails / total, 3) if total else 0.0,
        "total_requests": int(total),
    }

    os.makedirs(RESULTS, exist_ok=True)
    exists = os.path.exists(SUMMARY)
    with open(SUMMARY, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if not exists:
            w.writeheader()
        w.writerow(record)
    print("appended:", record)


if __name__ == "__main__":
    main()
