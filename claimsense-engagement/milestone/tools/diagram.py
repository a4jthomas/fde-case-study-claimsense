"""Draw the ClaimSense architecture as a vertical swimlane figure.

Usage: python diagram.py diagram.png

Three lanes: client systems (left), deterministic code (centre, one step per row),
model judgment (right, advisory only). Every arrow carries a flow id (D1 to D16)
defined in the flow table of 02-architecture.md. If a flow changes there, change it here.
"""
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyBboxPatch

out = sys.argv[1]
plt.rcParams["font.family"] = ["Arial", "DejaVu Sans"]

XMAX, YMIN, YMAX = 100, 1, 125
fig, ax = plt.subplots(figsize=(6.5, 6.5 * (YMAX - YMIN) / XMAX), dpi=250)
fig.subplots_adjust(0, 0, 1, 1)
ax.set_xlim(0, XMAX); ax.set_ylim(YMIN, YMAX); ax.axis("off")

BLUE, BLUE_BG = "#1F4E8C", "#E8F0FB"
GREY, GREY_BG = "#555555", "#F0F0F0"
ORG, ORG_BG = "#B85A0B", "#FDEBD3"
RED = "#8A2020"
INK = "#1A1A1A"

def zone(x0, x1, y0, y1, bg, edge, title, ls="-", lw=1.6, title_at="top"):
    ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc=bg, ec=edge, lw=lw, ls=ls))
    ty = y1 - 2.0 if title_at == "top" else y0 + 2.6
    ax.text((x0 + x1) / 2, ty, title, fontsize=9, fontweight="bold", color=edge, ha="center", va="center")

# geometry
S, BH, BW = 11.5, 7.0, 32          # row spacing, box height, deterministic box width
CX = 51                             # deterministic lane centre
Y = {}                              # row y centres
names = ["gw", "lb", "ig", "tr", "ev", "cv"]
for i, k in enumerate(names):
    Y[k] = 106 - i * S
Y["dr"] = Y["cv"] - S * 0.55        # drafter sits between coverage and output guardrail
Y["og"] = Y["cv"] - S * 1.1
Y["ro"] = Y["og"] - S
Y["wr"] = Y["ro"] - S

zone(33.5, 69.5, 2.5, 114.5, BLUE_BG, BLUE, "DETERMINISTIC CODE\ndecides every outcome", title_at="bottom")
zone(1, 27, 78, 114.5, GREY_BG, GREY, "CLIENT SYSTEMS", ls="--")
zone(77, 99.5, Y["dr"] - 12.5, 100, ORG_BG, ORG, "MODEL JUDGMENT", ls="--", lw=2.2)
ax.text(88.25, 93.6, "advisory text only,\nnever a decision", fontsize=7.5, color=ORG, ha="center", va="center", style="italic")

boxes = {}
def box(key, cx, cy, w, h, title, sub=None, fc="white", ec=INK, lw=1.3):
    boxes[key] = (cx, cy, w, h)
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h, boxstyle="round,pad=0,rounding_size=1.0",
                                fc=fc, ec=ec, lw=lw, zorder=3))
    if sub:
        ax.text(cx, cy + 1.3, title, fontsize=9.5, fontweight="bold", ha="center", va="center", color=INK, zorder=4)
        ax.text(cx, cy - 1.6, sub, fontsize=8, ha="center", va="center", color="#333333", zorder=4)
    else:
        ax.text(cx, cy, title, fontsize=9.5, fontweight="bold", ha="center", va="center", color=INK, zorder=4)

def tag(text, at, ha="left", va="center", fs=8):
    ax.text(at[0], at[1], text, fontsize=fs, ha=ha, va=va, color=INK, fontweight="bold", zorder=6,
            bbox=dict(fc="white", ec="none", pad=0.8, alpha=0.96), linespacing=1.1)

def route(points, text=None, at=None, ha="left", va="center", color=INK, ls="-"):
    xs, ys = zip(*points)
    ax.plot(xs[:-1], ys[:-1], color=color, lw=1.4, ls=ls, solid_capstyle="butt", zorder=2)
    ax.annotate("", xy=points[-1], xytext=points[-2], zorder=2,
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.4, ls=ls, shrinkA=0, shrinkB=0, mutation_scale=11))
    if text:
        tag(text, at, ha=ha, va=va)

# ---- boxes -------------------------------------------------------------
ADJ_Y = 119.5
box("adj", CX, ADJ_Y, 28, 6.0, "Adjuster seat", "API key = one adjuster", ec=GREY)
box("gw", CX, Y["gw"], BW, BH, "Governed API gateway", "auth, per-adjuster scope")
box("lb", CX, Y["lb"], BW, BH, "Load bundle", "claim + policy + documents")
box("ig", CX, Y["ig"], BW, BH, "Input guardrail", "quarantine instruction-like text")
box("tr", CX, Y["tr"], BW, BH, "Triage rules", "category, total loss, fraud")
box("ev", CX, Y["ev"], BW, BH, "Evidence rules", "required vs on-file documents")
box("cv", CX, Y["cv"], BW, BH, "Coverage rules", "verdict + payable amount")
box("og", CX, Y["og"], BW, BH, "Output guardrail", "payment must cite the policy")
box("ro", CX, Y["ro"], BW, BH, "Handoff router", "first-match queue rules")
box("wr", CX, Y["wr"], BW, BH, "Idempotent write-back", "queue + recommendation")

CLW = 21
box("cs", 14, Y["gw"], CLW, BH, "Claims system", ec=GREY)
box("pa", 14, Y["lb"], CLW, BH, "Policy admin", ec=GREY)
box("dm", 14, Y["ig"], CLW, BH, "Document mgmt", "/ OCR", ec=GREY)
box("hq", 14, Y["wr"], CLW, BH, "Human queues", "five queues", ec=GREY)

MX, MW = 88.25, 20
box("ns", MX, Y["ig"], MW, BH, "Summarizer", "reads sanitized text only", fc="#FFF6E8", ec=ORG, lw=1.8)
box("dr", MX, Y["dr"], MW, BH, "Recommendation", "drafter (wording only)", fc="#FFF6E8", ec=ORG, lw=1.8)
box("al", MX, Y["gw"], MW, BH, "Audit log", "every request", ec=INK)

# ---- arrows ------------------------------------------------------------
def gap_mid(a, b):
    return (Y[a] + Y[b]) / 2

def down(a, b, text=None):
    y0, y1 = Y[a] - BH / 2, Y[b] + BH / 2
    route([(CX, y0), (CX, y1)], text, (CX + 2, (y0 + y1) / 2))

route([(CX, ADJ_Y - 3.0), (CX, Y["gw"] + BH / 2)], "D1 request + key", (CX + 2, (ADJ_Y - 3.0 + Y["gw"] + BH / 2) / 2))

# gateway <-> client systems: bus at x=32
TRUNK = 32
ax.plot([CX - BW / 2, TRUNK], [Y["gw"], Y["gw"]], color=INK, lw=1.4, zorder=2)
ax.plot([TRUNK, TRUNK], [Y["gw"], Y["ig"]], color=INK, lw=1.4, zorder=2)
for key, rowkey, ids in (("cs", "gw", "D2 / D5"), ("pa", "lb", "D3 / D6"), ("dm", "ig", "D4 / D7")):
    x_edge = boxes[key][0] + boxes[key][2] / 2
    y = Y[rowkey]
    ax.annotate("", xy=(x_edge, y), xytext=(TRUNK, y), zorder=2,
                arrowprops=dict(arrowstyle="<|-|>", color=INK, lw=1.4, shrinkA=0, shrinkB=0, mutation_scale=11))
    tag(ids, (28.8, y + 2.3), ha="center", fs=7.5)
tag("D2 to D4: scoped read\nD5 to D7: rows returned", (14, Y["ig"] - 8.2), ha="center", fs=7.5)

down("gw", "lb", "D5-D7 rows")
down("lb", "ig", "D8 bundle")
down("ig", "tr", "D8b structured\nfields only")
down("tr", "ev", "D8c")
down("ev", "cv", "D8d")

# input guardrail -> summarizer (D9), summarizer -> drafter (D10)
route([(CX + BW / 2, Y["ig"]), (MX - MW / 2, Y["ig"])])
tag("D9", (73.3, Y["ig"] + 2.3), ha="center", fs=7.5)
route([(MX, Y["ig"] - BH / 2), (MX, Y["dr"] + BH / 2)], "D10 summary\n(untrusted)", (MX - 1.4, (Y["ig"] + Y["dr"]) / 2), ha="right")

# coverage -> drafter (D11): elbow through the right gutter
GX = 74.5
route([(CX + BW / 2, Y["cv"]), (GX, Y["cv"]), (GX, Y["dr"]), (MX - MW / 2, Y["dr"])])
tag("D11", (73.0, Y["cv"] + 2.3), ha="center", fs=7.5)

# drafter -> output guardrail (D12)
route([(MX, Y["dr"] - BH / 2), (MX, Y["og"]), (CX + BW / 2, Y["og"])], "D12 draft", (80, Y["og"] - 2.0), ha="center")

down("og", "ro", "D13 checked or BLOCK")
down("ro", "wr", "D14")
route([(CX - BW / 2, Y["wr"]), (14 + CLW / 2, Y["wr"])])
tag("D14b queue\n+ payload", (29.8, Y["wr"] + 4.3), ha="center", fs=7.5)

# write-back -> gateway (D15) along the right gutter; gateway -> audit log (D16)
D15X = 71.3
route([(CX + BW / 2, Y["wr"]), (D15X, Y["wr"]), (D15X, Y["gw"] - 2.2), (CX + BW / 2, Y["gw"] - 2.2)], color=RED)
tag("D15 idempotent\nwrite via gateway", (72.6, Y["wr"] + 5), ha="left", fs=8)
route([(CX + BW / 2, Y["gw"] + 1.6), (MX - MW / 2, Y["gw"] + 1.6)], ls=(0, (2, 2)))
tag("D16", (73.3, Y["gw"] + 3.9), ha="center", fs=7.5)

fig.savefig(out, pad_inches=0)
print("saved", out)
