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

fig, ax = plt.subplots(figsize=(13, 7.8))
ax.set_xlim(0, 13)
ax.set_ylim(0, 8.2)
ax.axis("off")


def box(x, y, w, h, fc, ec, rad=0.08, lw=1.4, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.02,rounding_size={rad}",
                                fc=fc, ec=ec, lw=lw, ls=ls, zorder=2))


def text(x, y, s, size=10, weight="normal", ha="center", va="center", color="#1a1a1a"):
    ax.text(x, y, s, fontsize=size, weight=weight, ha=ha, va=va, color=color, zorder=3)


def arrow(p1, p2, style="-|>", rad=0.0, color="#444", lw=1.6, ls="-"):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=16,
                                 connectionstyle=f"arc3,rad={rad}", color=color,
                                 lw=lw, ls=ls, zorder=1))


text(6.5, 7.85, "ScaleKV: distributed key-value store", size=16, weight="bold")

# client
box(0.3, 3.2, 2.1, 1.7, CLIENT, CLIENT_E)
text(1.35, 4.55, "Clients", size=11, weight="bold")
text(1.35, 4.15, "Locust load gen", size=9)
text(1.35, 3.75, "partition-aware", size=8.5, color="#3f6f3f")
text(1.35, 3.45, "smart client", size=8.5, color="#3f6f3f")

# nodes: each is now TWO separately deployable processes/containers
node_x = [3.4, 6.6, 9.8]
NW = 2.5
NODE_TOP, NODE_BOT = 7.35, 0.95
for i, x in enumerate(node_x):
    box(x, NODE_BOT, NW, NODE_TOP - NODE_BOT, NODEBG, NODE_E, rad=0.1, lw=1.4, ls="--")
    text(x + NW / 2, NODE_TOP - 0.22, f"Node {i}  (one VM)", size=10, weight="bold")

    # stateless gateway container
    box(x + 0.15, 4.55, NW - 0.3, 2.15, STATELESS, STATELESS_E, rad=0.05, lw=1.3)
    text(x + NW / 2, 6.45, "Gateway (stateless)", size=9, weight="bold", color=STATELESS_E)
    text(x + NW / 2, 6.18, "own container/process", size=7.5, color="#555")
    for j, line in enumerate(["HTTP API", "rate limiter", "admission / shed",
                              "hash-ring router", "repl. coordinator", "read cache"]):
        text(x + NW / 2, 5.88 - j * 0.24, line, size=8)

    # HTTP hop down to this node's own storage service
    arrow((x + NW / 2, 4.55), (x + NW / 2, 3.75), color="#555", lw=1.6, style="<|-|>")
    text(x + NW / 2, 4.16, "HTTP (localhost)", size=7, color="#555")

    # stateful storage service, own container
    box(x + 0.15, 1.65, NW - 0.3, 2.05, STATEFUL, STATEFUL_E, rad=0.05, lw=1.3)
    text(x + NW / 2, 3.5, "Storage service (stateful)", size=9, weight="bold", color=STATEFUL_E)
    text(x + NW / 2, 3.23, "own container/process", size=7.5, color="#555")
    text(x + NW / 2, 2.9, "in-memory map", size=8)
    text(x + NW / 2, 2.6, "append-only log", size=8)
    text(x + NW / 2, 2.26, "1 shard + replicas", size=8, color="#666")
    text(x + NW / 2, 1.9, "no public port", size=7.5, color="#a05a10")

# client -> cluster arrow
arrow((2.45, 4.05), (3.35, 4.05), color=CLIENT_E, lw=2.0)
text(2.9, 4.35, "route to\nkey owner", size=8, color="#3f6f3f")

# gateway-to-gateway replication arrows (curved, upper band)
arrow((node_x[0] + NW, 5.6), (node_x[1], 5.6), rad=-0.3, color=STATELESS_E, lw=1.8)
arrow((node_x[1] + NW, 5.6), (node_x[2], 5.6), rad=-0.3, color=STATELESS_E, lw=1.8)
arrow((node_x[2] + NW / 2, 7.35), (node_x[0] + NW / 2, 7.35), rad=0.22, color=STATELESS_E, lw=1.6, ls="--")
text(6.5, 7.6, "consistent-hash ring  +  leader → follower replication (/internal/*, admission-capped)",
     size=8.5, color=STATELESS_E, weight="bold")

# footer note
text(6.5, 0.55, "Same image, two roles selected by CMD. Gateway and storage restart, "
     "redeploy, and scale independently -- killing a gateway loses no data.",
     size=8.5, color="#555")
text(6.5, 0.22, "Scale out = add nodes (node_count 1/3/5). Scale up = bigger machine_type.",
     size=8.5, color="#555")

plt.tight_layout()
for ext in ("png", "svg"):
    out = os.path.join(HERE, f"architecture.{ext}")
    plt.savefig(out, dpi=150, bbox_inches="tight")
    print("wrote", out)
