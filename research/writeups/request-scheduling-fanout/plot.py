"""Plot all paired family observations from analyze.py."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter


def plot(csv_path, output):
    with csv_path.open() as stream:
        rows = list(csv.DictReader(stream))
    fig, axes = plt.subplots(1, 2, figsize=(9, 4.6), sharex=True, sharey=True)
    for ax, (policy, title) in zip(axes, [("sjf", "Shortest prefix first"), ("split", "SPLIT with work stealing")]):
        matches = [r for r in rows if r["policy"] == policy]
        req = [float(r["mean_request_change_pct"]) for r in matches]
        family = [float(r["family_change_pct"]) for r in matches]
        opposite = [x * y < 0 for x, y in zip(req, family)]
        for flag, color in [(False, "#788795"), (True, "#b1431b")]:
            points = [(x, y) for x, y, selected in zip(req, family, opposite) if selected == flag]
            if points:
                xx, yy = zip(*points)
                ax.scatter(xx, yy, s=9, color=color, alpha=.5, linewidths=0, rasterized=True)
        ax.set_title(title, fontsize=12, loc="left", fontweight="bold", pad=8)
        ax.set_xscale("symlog", linthresh=2)
        ax.set_yscale("symlog", linthresh=2)
        ax.axhline(0, color="#464c50", linewidth=.7)
        ax.axvline(0, color="#464c50", linewidth=.7)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_xlabel("Change in family's mean request latency")
        ax.text(.03, .97, f"{sum(opposite)} of {len(matches)} move in opposite directions", color="#9c3b19",
                transform=ax.transAxes, ha="left", va="top", fontsize=8,
                bbox={"boxstyle": "round,pad=.25", "fc": "white", "ec": "none", "alpha": .85})
    ticks = (-200, -50, -10, -2, 0, 2, 10, 50, 200)
    for axis in (axes[0].xaxis, axes[0].yaxis):
        lo, hi = axis.get_view_interval()
        axis.set_ticks([value for value in ticks if lo <= value <= hi])
        axis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
    axes[0].set_ylabel("Change in family makespan")
    fig.subplots_adjust(left=.105, right=.98, bottom=.20, top=.89, wspace=.10)
    nseeds = len({r["seed"] for r in rows})
    fig.text(.105, .043, f"Each point is one family and seed, relative to FCFS ({nseeds} seeds). Both axes are linear within ±2% and logarithmic beyond.", fontsize=8.5)
    fig.savefig(output, dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plot(args.csv, args.output)
