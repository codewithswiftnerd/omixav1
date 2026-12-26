"""One plain picture per analysis, drawn from the numbers stored with the result. The page and the Word file use the same one.

Uses matplotlib's Figure directly rather than pyplot, which isn't safe when several people ask at once.
"""
from __future__ import annotations

import io
import textwrap

INK, MAIN, SOFT = "#1d1233", "#381593", "#b9a8e6"
PARTS = ["#381593", "#7b57d1", "#b9a8e6", "#5c5470", "#8f879f", "#c9c4d4", "#1d1233", "#e3dcf5"]


def _wrap(t, n=26):
    return "\n".join(textwrap.wrap(str(t), n)[:3])


def png(chart: dict, title: str = "") -> bytes:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    kind = chart["type"]
    rows = len(chart.get("bars") or chart.get("rows") or chart.get("boxes") or [])
    fig = Figure(figsize=(6.4, max(2.4, 0.42 * rows + 1.3) if kind != "scatter" else 4.2), dpi=160, layout="constrained", facecolor="white")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    if kind == "bar":
        b = ax.barh([_wrap(a) for a, _ in chart["bars"]], [n for _, n in chart["bars"]], color=MAIN, height=.62)
        ax.bar_label(b, padding=3, fontsize=8, color=INK)
        ax.invert_yaxis()
        ax.xaxis.get_major_locator().set_params(integer=True)
        ax.margins(x=.1)
    elif kind == "stacked":
        names, left = [_wrap(r) for r in chart["rows"]], [0.0] * len(chart["rows"])
        for i, (label, vals) in enumerate(chart["parts"]):
            colour = PARTS[i % len(PARTS)]
            b = ax.barh(names, vals, left=left, color=colour, label=_wrap(label, 22), height=.62, edgecolor="white", linewidth=.8)
            ax.bar_label(b, labels=[f"{v:.0f}%" if v >= 7 else "" for v in vals], label_type="center", fontsize=7.5, color="white" if i % len(PARTS) in (0, 1, 3, 6) else INK)
            left = [a + v for a, v in zip(left, vals)]
        ax.invert_yaxis()
        ax.set_xlim(0, 100)
        fig.legend(loc="outside lower center", ncols=min(4, len(chart["parts"])), fontsize=7.5, frameon=False)
    elif kind == "box":
        stats = [{"label": _wrap(b["label"]), "whislo": b["lo"], "q1": b["q1"], "med": b["median"], "q3": b["q3"], "whishi": b["hi"], "mean": b["mean"], "fliers": b["out"]} for b in chart["boxes"]]
        ax.bxp(stats, vert=False, showmeans=True, patch_artist=True, widths=.55, boxprops={"facecolor": SOFT, "edgecolor": MAIN}, medianprops={"color": INK, "linewidth": 1.6}, whiskerprops={"color": MAIN}, capprops={"color": MAIN},
               meanprops={"marker": "D", "markerfacecolor": MAIN, "markeredgecolor": MAIN, "markersize": 4}, flierprops={"marker": "o", "markersize": 3, "markeredgecolor": MAIN, "markerfacecolor": "none"})
        ax.invert_yaxis()
    elif kind == "scatter":
        x, y = [p[0] for p in chart["points"]], [p[1] for p in chart["points"]]
        ax.scatter(x, y, s=16, color=MAIN, alpha=.55, linewidths=0)
        m, c = chart["line"]
        ax.plot([min(x), max(x)], [m * min(x) + c, m * max(x) + c], color=INK, linewidth=1.4)
        ax.set_ylabel(_wrap(chart["y"], 44), fontsize=8.5, color=INK)
    elif kind == "effects":
        for i, (_, b, lo, hi) in enumerate(chart["rows"]):
            ax.plot([lo, hi], [i, i], color=MAIN, linewidth=1.6)
            ax.plot(b, i, "o", color=MAIN, markersize=5.5)
        if chart.get("log"):
            from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter
            ax.set_xscale("log")
            ax.xaxis.set_major_locator(LogLocator(subs=(1, 2, 5)))
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
            ax.xaxis.set_minor_formatter(NullFormatter())
        ax.axvline(chart["zero"], color="#8f879f", linewidth=1, linestyle="--")
        ax.set_yticks(range(len(chart["rows"])), [_wrap(r[0]) for r in chart["rows"]])
        ax.set_ylim(len(chart["rows"]) - .5, -.5)
    ax.set_xlabel(_wrap(chart.get("x") or "", 70), fontsize=8.5, color=INK)
    ax.tick_params(labelsize=8, colors=INK)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#8f879f")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()
