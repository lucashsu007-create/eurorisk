"""Static figures for the README (matplotlib, reads the SQLite database only).

    uv run python scripts/figures.py curves
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from eurorisk import db  # noqa: E402
from eurorisk.config import REPO_ROOT, load_config  # noqa: E402
from eurorisk.curve import SvenssonParams, svensson_zero_pct  # noqa: E402

OUT = REPO_ROOT / "docs" / "figures"
CURVE_DATES = ["2007-06-29", "2019-08-30", "2026-12-02"]
COLORS = ["#1f4e79", "#c55a11", "#2e7d32"]


def fig_curves(conn: sqlite3.Connection) -> Path:
    params = db.read_curve_params(conn)
    t = np.linspace(0.25, 30, 300)
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    for d, col in zip(CURVE_DATES, COLORS, strict=True):
        for cid, style, label in [("G_N_A", "-", "AAA"), ("G_N_C", "--", "all govt")]:
            row = params[(params.date == d) & (params.curve_id == cid)].iloc[0]
            ax.plot(t, svensson_zero_pct(SvenssonParams.from_row(row), t), style, color=col,
                    lw=1.8 if cid == "G_N_A" else 1.0, label=f"{d} {label}")
        sr = db.read_ecb_rates(conn, "G_N_A", "SR")
        pts = sr[sr.date == d]
        ax.plot(pts.tenor_y, pts.rate_pct, "o", color=col, ms=4, mfc="white")
    ax.axhline(0, color="grey", lw=0.6)
    ax.set_xlabel("maturity (years)")
    ax.set_ylabel("zero rate, % (continuous compounding)")
    ax.set_title("ECB euro-area yield curves rebuilt from Svensson parameters\n"
                 "lines: rebuilt curve; circles: ECB-published AAA spot rates", fontsize=10)
    ax.legend(fontsize=7, ncol=3, loc="center right")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "curves.png"
    fig.savefig(path)
    plt.close(fig)
    return path


FIGURES = {"curves": fig_curves}


def main(names: list[str]) -> None:
    cfg = load_config()
    with db.connect(cfg.db) as conn:
        for name in names or list(FIGURES):
            print(FIGURES[name](conn))


if __name__ == "__main__":
    main(sys.argv[1:])
    _ = pd  # pandas is used through db helpers
