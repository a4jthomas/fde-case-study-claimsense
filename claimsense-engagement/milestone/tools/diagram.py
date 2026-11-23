import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyBboxPatch

out = sys.argv[1]
W, H = 120, 72
fig, ax = plt.subplots(figsize=(12, 7.2), dpi=200)
ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")

DET_BG, DET_EDGE = "#EAF1FB", "#2F5D9B"
CLI_BG, CLI_EDGE = "#EFEFEF", "#666666"
MOD_BG, MOD_EDGE = "#FDEBD3", "#C2610C"
FS = 10

ax.add_patch(Rectangle((0.5, 0.5), W - 1, H - 1, fc=DET_BG, ec=DET_EDGE, lw=2))
ax.text(2, H - 2, "DETERMINISTIC CODE: decides every outcome", fontsize=11, fontweight="bold", color=DET_EDGE, va="center")

ax.add_patch(Rectangle((50, 41), 20, 28, fc=CLI_BG, ec=CLI_EDGE, lw=1.5, ls="--"))
ax.text(60, 67.6, "CLIENT SYSTEMS", fontsize=9, fontweight="bold", color=CLI_EDGE, ha="center", va="center")

ax.add_patch(Rectangle((58, 14), 58, 19, fc=MOD_BG, ec=MOD_EDGE, lw=2.5, ls="--"))
ax.text(59.5, 15.8, "MODEL JUDGMENT: advisory only", fontsize=9.5, fontweight="bold", color=MOD_EDGE, ha="left", va="center")

boxes = {}
def box(key, cx, cy, w, h, text, fc="white", ec="#333333", lw=1.4, fs=FS):
    boxes[key] = (cx, cy, w, h)
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.8",
                                fc=fc, ec=ec, lw=lw))
    ax.text(cx, cy, text, fontsize=fs, ha="center", va="center", linespacing=1.15)

def clip(key, tx, ty):
    cx, cy, w, h = boxes[key]
    dx, dy = tx - cx, ty - cy
    sx = (w / 2) / abs(dx) if dx else 1e9
    sy = (h / 2) / abs(dy) if dy else 1e9
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s

def label(text, at, ha="center"):
    ax.text(at[0], at[1], text, fontsize=8.5, ha=ha, va="center", color="#111111",
            bbox=dict(fc="white", ec="none", pad=0.8, alpha=0.95), zorder=5)

def arrow(a, b, text, at, ls="-", color="#222222", ha="center", pa=None, pb=None):
    ca, cb = boxes[a][:2], boxes[b][:2]
    p1 = pa or clip(a, *cb)
    p2 = pb or clip(b, *ca)
    ax.annotate("", xy=p2, xytext=p1,
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.4, ls=ls, shrinkA=0, shrinkB=0, mutation_scale=13))
    label(text, at, ha)

def elbow(points, text, at, ha="center"):
    xs, ys = zip(*points)
    ax.plot(xs[:-1], ys[:-1], color="#222222", lw=1.4)
    ax.annotate("", xy=points[-1], xytext=points[-2],
                arrowprops=dict(arrowstyle="-|>", color="#222222", lw=1.4, shrinkA=0, shrinkB=0, mutation_scale=13))
    label(text, at, ha)

box("adj", 9, 36, 14, 6, "Adjuster seat\n(API key)")
box("gw", 30, 44, 20, 10, "Governed API\ngateway\nauth, scope, audit", fs=9.5)
box("cs", 60, 62, 16, 6, "Claims system")
box("pa", 60, 54, 16, 6, "Policy admin")
box("dm", 60, 46, 16, 6, "Document mgmt\n/ OCR")
box("lb", 86, 58, 14, 6, "Load bundle")
box("ig", 86, 45, 14, 6, "Input guardrail\nquarantine", fs=9.5)
box("tr", 109, 62, 18, 6, "Triage rules")
box("ev", 109, 52, 18, 6, "Evidence rules")
box("cv", 109, 42, 18, 6, "Coverage rules\nverdict, payable", fs=9.5)
box("ns", 70, 24, 19, 7, "Narrative\nsummarizer", fc="#FFF6E8", ec=MOD_EDGE, lw=1.8)
box("dr", 102, 24, 19, 7, "Recommendation\ndrafter (wording)", fc="#FFF6E8", ec=MOD_EDGE, lw=1.8)
box("og", 102, 8, 20, 6, "Output guardrail\ncitation tripwire", fs=9.5)
box("ro", 74, 8, 20, 6, "Handoff router\nfirst-match queue", fs=9.5)
box("wr", 46, 8, 18, 6, "Idempotent\nwrite-back")
box("hq", 16, 8, 18, 6, "Human queues\n(5)")
box("al", 30, 28, 14, 6, "Audit log")

arrow("adj", "gw", "D1 request + key", (9, 31.2))
arrow("gw", "cs", "D2", (47, 56.2))
arrow("gw", "pa", "D3", (46.5, 51.6))
arrow("gw", "dm", "D4", (46.5, 44.2))
ax.text(52, 38.6, "D2 to D4: scoped reads\nD5 to D7: rows to the bundle",
        fontsize=8.5, ha="center", va="center", color="#333333")
arrow("cs", "lb", "D5", (74, 61.2))
arrow("pa", "lb", "D6", (74, 57.0))
arrow("dm", "lb", "D7", (74.5, 51.6))
arrow("lb", "ig", "D8", (87.3, 51.5), ha="left")
elbow([(93, 45), (96.5, 45), (96.5, 62), (100, 62)], "D8b structured\nfields only", (86, 66.2), ha="center")
arrow("tr", "ev", "D8c", (111, 57))
arrow("ev", "cv", "D8d", (111, 47))
arrow("ig", "ns", "D9 sanitized text", (78.5, 36.5), ha="right")
arrow("ns", "dr", "D10 summary", (86, 26.4), ls="--", color=MOD_EDGE)
arrow("cv", "dr", "D11 verdict,\npayable,\ncitation", (103.5, 36), ha="right")
arrow("dr", "og", "D12 draft", (102.5, 12.5), ha="left")
arrow("og", "ro", "D13 checked\nor BLOCK", (83.5, 2.4))
arrow("ro", "wr", "D14", (59.5, 10.6))
arrow("wr", "hq", "D14b queue\n+ payload", (31, 11.6))
arrow("wr", "gw", "D15 idempotent write\nvia gateway", (40.5, 19), ha="right")
arrow("gw", "al", "D16 every\nrequest", (29.3, 34), ls=":", ha="right")

fig.savefig(out, bbox_inches="tight", pad_inches=0.05)
print("saved", out)
