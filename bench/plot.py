"""Produce the scalability-results figures from bench/results/summary.csv.

Outputs:
    throughput_vs_nodes.png   throughput vs cluster size, one line per machine (the
                              required results slide; base-vs-performant overlay = bonus)
    latency_vs_nodes.png      p95/p99 latency vs cluster size

Usage:  python bench/plot.py
"""
import csv
import os
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RESULTS = os.path.join(os.path.dirname(__file__), "results")
SUMMARY = os.path.join(RESULTS, "summary.csv")


def load():
    by_machine = defaultdict(list)
    with open(SUMMARY, newline="") as f:
        for r in csv.DictReader(f):
            by_machine[r["machine"]].append(r)
    for rows in by_machine.values():
        rows.sort(key=lambda r: int(r["nodes"]))
    return by_machine


def plot_throughput(by_machine):
    plt.figure(figsize=(7, 4.5))
    for machine, rows in by_machine.items():
        xs = [int(r["nodes"]) for r in rows]
        ys = [float(r["throughput_rps"]) for r in rows]
        plt.plot(xs, ys, marker="o", label=machine)
    plt.title("ScaleKV throughput vs cluster size")
    plt.xlabel("Nodes")
    plt.ylabel("Throughput (req/s)")
    plt.grid(True, alpha=0.3)
    plt.legend()
    out = os.path.join(RESULTS, "throughput_vs_nodes.png")
    plt.tight_layout()
    plt.savefig(out, dpi=150)
    print("wrote", out)


def plot_latency(by_machine):
    plt.figure(figsize=(7, 4.5))
    for machine, rows in by_machine.items():
        xs = [int(r["nodes"]) for r in rows]
        plt.plot(xs, [float(r["p95_ms"]) for r in rows], marker="o", label=f"{machine} p95")
        plt.plot(xs, [float(r["p99_ms"]) for r in rows], marker="s", linestyle="--",
                 label=f"{machine} p99")
    plt.title("ScaleKV latency vs cluster size")
    plt.xlabel("Nodes")
    plt.ylabel("Latency (ms)")
    plt.grid(True, alpha=0.3)
    plt.legend()
    out = os.path.join(RESULTS, "latency_vs_nodes.png")
    plt.tight_layout()
    plt.savefig(out, dpi=150)
    print("wrote", out)


if __name__ == "__main__":
    data = load()
    plot_throughput(data)
    plot_latency(data)
