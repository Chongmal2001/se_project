"""Render the ScaleKV architecture figure to docs/architecture.png and .svg."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

HERE = os.path.dirname(os.path.abspath(__file__))

STATELESS = "#cfe3f7"
STATELESS_E = "#2f6db0"
STATEFUL = "#fde3c2"
STATEFUL_E = "#c9791d"
NODEBG = "#f4f4f4"
NODE_E = "#8a8a8a"
CLIENT = "#d8f0d8"
CLIENT_E = "#3f8f3f"

fig, ax = plt.subplots(figsize=(13, 7.2))
ax.set_xlim(0, 13)
ax.set_ylim(0, 7.6)
ax.axis("off")


def box(x, y, w, h, fc, ec, rad=0.08, lw=1.4):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.02,rounding_size={rad}",
                                fc=fc, ec=ec, lw=lw, zorder=2))


def text(x, y, s, size=10, weight="normal", ha="center", va="center", color="#1a1a1a"):
    ax.text(x, y, s, fontsize=size, weight=weight, ha=ha, va=va, color=color, zorder=3)


def arrow(p1, p2, style="-|>", rad=0.0, color="#444", lw=1.6, ls="-"):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=16,
                                 connectionstyle=f"arc3,rad={rad}", color=color,
                                 lw=lw, ls=ls, zorder=1))


text(6.5, 7.25, "ScaleKV: distributed key-value store", size=16, weight="bold")

# client
box(0.3, 3.0, 2.1, 1.7, CLIENT, CLIENT_E)
text(1.35, 4.35, "Clients", size=11, weight="bold")
text(1.35, 3.95, "Locust load gen", size=9)
text(1.35, 3.55, "partition-aware", size=8.5, color="#3f6f3f")
text(1.35, 3.25, "smart client", size=8.5, color="#3f6f3f")

# nodes
node_x = [3.4, 6.6, 9.8]
NW, NH = 2.5, 4.7
for i, x in enumerate(node_x):
    box(x, 1.2, NW, NH, NODEBG, NODE_E, rad=0.1, lw=1.6)
    text(x + NW / 2, 5.62, f"Node {i}  (one VM)", size=10, weight="bold")
    # stateless sub-box
    box(x + 0.15, 3.35, NW - 0.3, 2.05, STATELESS, STATELESS_E, rad=0.05, lw=1.1)
    text(x + NW / 2, 5.18, "Stateless tier", size=9, weight="bold", color=STATELESS_E)
    for j, line in enumerate(["HTTP API", "rate limiter", "admission / shed",
                              "hash-ring router", "repl. coordinator"]):
        text(x + NW / 2, 4.85 - j * 0.30, line, size=8)
    # stateful sub-box
    box(x + 0.15, 1.45, NW - 0.3, 1.55, STATEFUL, STATEFUL_E, rad=0.05, lw=1.1)
    text(x + NW / 2, 2.72, "Stateful store", size=9, weight="bold", color=STATEFUL_E)
    text(x + NW / 2, 2.36, "in-memory map", size=8)
    text(x + NW / 2, 2.06, "append-only log", size=8)
    text(x + NW / 2, 1.72, "1 shard + replicas", size=8, color="#666")

# client -> cluster arrow
arrow((2.45, 3.85), (3.35, 3.85), color=CLIENT_E, lw=2.0)
text(2.9, 4.15, "route to\nkey owner", size=8, color="#3f6f3f")

# ring / replication arrows between nodes (curved, below)
arrow((node_x[0] + NW, 2.2), (node_x[1], 2.2), rad=-0.35, color=STATEFUL_E, lw=1.8)
arrow((node_x[1] + NW, 2.2), (node_x[2], 2.2), rad=-0.35, color=STATEFUL_E, lw=1.8)
arrow((node_x[2] + NW / 2, 1.2), (node_x[0] + NW / 2, 1.2), rad=0.28, color=STATEFUL_E, lw=1.6, ls="--")
text(6.5, 0.72, "consistent-hash ring  +  leader → follower replication",
     size=9, color=STATEFUL_E, weight="bold")

# footer note
text(6.5, 0.28, "Same image on every node. Scale out = add nodes (node_count 1/3/5). "
     "Scale up = bigger machine_type.", size=8.5, color="#555")

plt.tight_layout()
for ext in ("png", "svg"):
    out = os.path.join(HERE, f"architecture.{ext}")
    plt.savefig(out, dpi=150, bbox_inches="tight")
    print("wrote", out)
