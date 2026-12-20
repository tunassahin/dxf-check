"""Draw docs/check.png: the draft bracket with its issues, and the fixed one with its cutting order.

    python docs/make_figures.py
"""

import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dxfcheck import check_file  # noqa: E402

INK, HOLE, BAD, OPEN, GREY = "#16181d", "#1f4e79", "#c2410c", "#b91c1c", "#9aa3ad"
LABEL = {"open": "open contour", "duplicate": "line drawn twice", "small-hole": "hole < thickness",
         "narrow-web": "web < thickness"}


def draw(ax, rep, issues=True, order=False):
    for k, c in enumerate(rep.contours):
        xs, ys = zip(*(c.poly + ([c.poly[0]] if c.closed else [])))
        col = INK if c.role == "outline" else HOLE if c.role == "hole" else OPEN
        if c.role == "outline":
            ax.fill(xs, ys, color="#e8edf3", zorder=0)
        if c.role == "hole":
            ax.fill(xs, ys, color="white", zorder=1)
        ax.plot(xs, ys, color=col, lw=1.6 if c.role != "open" else 2.2, zorder=2, solid_capstyle="round", solid_joinstyle="round")
    if issues:
        offsets = {"open": (0, -22), "duplicate": (0, 12), "small-hole": (22, 10), "narrow-web": (14, 24)}
        for i in rep.issues:
            ax.add_patch(plt.Circle((i.x, i.y), 6, fill=False, color=BAD, lw=2, zorder=4))
            dx, dy = offsets.get(i.kind, (0, 10))
            ax.annotate(LABEL.get(i.kind, i.kind), (i.x, i.y), (i.x + dx, i.y + dy), color=BAD, fontsize=9,
                        ha="center", arrowprops={"arrowstyle": "-", "color": BAD, "lw": 1}, zorder=5)
    if order:
        px, py = rep.bbox[0], rep.bbox[1]
        for n, k in enumerate(rep.order, 1):
            x, y = rep.contours[k].poly[0]
            ax.plot([px, x], [py, y], color=GREY, lw=1, ls=(0, (3, 3)), zorder=3)
            ax.scatter([x], [y], s=60, color=BAD, zorder=4)
            ax.text(x, y + 3.5, str(n), color=BAD, fontsize=9, ha="center", va="bottom", fontweight="bold", zorder=5)
            px, py = x, y
    ax.set_aspect("equal")
    ax.set_xlim(-12, 172)
    ax.set_ylim(-14, 106)
    ax.axis("off")


def main():
    draft = check_file(ROOT / "examples/bracket-draft.dxf", thickness=3)
    fixed = check_file(ROOT / "examples/bracket.dxf", thickness=3)
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.3))
    draw(axs[0], draft)
    axs[0].set_title(f"First draft, 3 mm steel: {len(draft.issues)} issues", loc="left", fontsize=11, color=INK)
    draw(axs[1], fixed, issues=False, order=True)
    t = fixed.time["total"]
    axs[1].set_title(f"Fixed: holes first, nearest next, {fixed.cut_length:.0f} mm cut, about {t:.0f} s",
                     loc="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(ROOT / "docs/check.png", dpi=140)


if __name__ == "__main__":
    main()
