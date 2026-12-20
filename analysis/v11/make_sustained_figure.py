#!/usr/bin/env python3
"""Supplementary figure: the 15-minute sustained runs (E11-11q), from their per-second series.

usage: python3 analysis/v11/make_sustained_figure.py OUT.pdf [--perf DIR]
reads  results/v11/perf_disk/sustained_{PBTI,B2}_900.jsonl (or those in --perf, e.g. an Amendment 08 EC2 tree)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FixedLocator, FormatStrFormatter, NullFormatter  # noqa: E402

PERF = Path(__file__).resolve().parents[2] / "results" / "v11" / "perf_disk"
# PBTI blue as in the other supplementary figures; the baseline in grey, dashed, so identity does not rest on colour.
STYLE = {"PBTI": dict(color="#257de0", linestyle="-", linewidth=1.0),
         "B2": dict(color="#6f6f6f", linestyle=(0, (4, 2)), linewidth=1.0)}


def series(system: str) -> list:
    (r,) = [json.loads(x) for x in (PERF / f"sustained_{system}_900.jsonl").read_text(encoding="utf-8").splitlines()
            if x.strip() and "host" not in json.loads(x)]
    if r["seconds"] != 900 or r["system"] != system:
        raise SystemExit(f"sustained_{system}_900: unexpected run {r['system']} {r['seconds']} s")
    return r["series"]


def main() -> None:
    global PERF
    args = sys.argv[1:]
    if "--perf" in args:
        i = args.index("--perf")
        PERF = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    out = Path(args[0])
    plt.rcParams.update({"font.size": 8, "axes.linewidth": 0.6, "lines.solid_capstyle": "round",
                         "pdf.fonttype": 42, "font.family": "DejaVu Sans"})
    fig, axes = plt.subplots(3, 2, figsize=(7.0, 6.2), sharex=True)
    (ab, al), (am, ac), (ar, ad) = axes
    for system in ("B2", "PBTI"):                                   # PBTI drawn last, on top
        s = series(system)
        t = [x["s"] / 60 for x in s]
        bins = {}
        for x in s:                                                 # backlog: largest value in each 10 s
            bins.setdefault(int(x["s"] // 10), []).append(x["backlog"])
        ab.plot([(k * 10 + 5) / 60 for k in sorted(bins)], [max(bins[k]) for k in sorted(bins)], label=system,
                **STYLE[system])
        al.plot(t, [x["lat_p99_ms"] for x in s], label=system, **dict(STYLE[system], linewidth=0.7))
        am.plot(t, [x["lat_p50_ms"] for x in s], label=system, **dict(STYLE[system], linewidth=0.7))
        ac.plot(t, [x["cpu_pct"] for x in s], label=system, **dict(STYLE[system], linewidth=0.7))
        ar.plot(t, [x["rss_mb"] for x in s], label=system, **STYLE[system])
        ad.plot(t, [x["db_mb"] * 2 ** 20 / 1e9 for x in s], label=system, **STYLE[system])       # MiB -> GB
    titles = {ab: "(a) Backlog, largest in each 10 s (messages)", al: "(b) p99 latency in each second (ms)",
              am: "(c) Median latency in each second (ms)", ac: "(d) CPU of the verifier (% of one core)",
              ar: "(e) Resident memory of the verifier (MiB)", ad: "(f) Database and write-ahead log (GB)"}
    for ax, title in titles.items():
        ax.set_title(title, loc="left", fontsize=8)
        ax.grid(True, color="#e6e6e6", linewidth=0.5)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(width=0.6, length=2.5)
    al.set_yscale("log")
    al.yaxis.set_major_locator(FixedLocator([20, 50, 100, 200, 500]))
    al.yaxis.set_major_formatter(FormatStrFormatter("%g"))
    al.yaxis.set_minor_formatter(NullFormatter())
    for ax in (am, ac, ar, ad):
        ax.set_ylim(bottom=0)
    for ax in (ar, ad):
        ax.set_xlabel("time (min)")
    ab.set_ylim(bottom=0)
    ab.set_xlim(0, 15.2)
    handles, labels = ab.get_legend_handles_labels()
    fig.legend(handles[::-1], labels[::-1], loc="upper center", ncol=2, frameon=False, handlelength=2.6)
    fig.tight_layout(pad=0.4, h_pad=0.9, w_pad=1.2, rect=(0, 0, 1, 0.965))
    fig.savefig(out, metadata={"CreationDate": None, "ModDate": None})


if __name__ == "__main__":
    main()
