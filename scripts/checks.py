"""Reproduce the numeric claims in the README from the database (run `make all` first).

    uv run python scripts/checks.py

1. ECB consistency (D13): rebuilt zero rates against every published ECB spot rate.
2. P&L explain: share of the variance of the daily P&L (carry removed) that the key-rate DV01s
   times the key-rate moves explain.
"""

from __future__ import annotations

import sqlite3

import pandas as pd

from eurorisk import db
from eurorisk.analysis import pnl_explain
from eurorisk.config import load_config
from eurorisk.curve import SvenssonParams, svensson_zero_pct


def ecb_consistency(conn: sqlite3.Connection) -> None:
    p = db.read_curve_params(conn)
    r = pd.read_sql("SELECT date, curve_id, tenor_y, rate_pct FROM ecb_rates WHERE kind = 'SR'", conn)
    m = r.merge(p, on=["date", "curve_id"])
    params = SvenssonParams(*(m[c].to_numpy() for c in ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]))
    m["err_bp"] = 100 * (svensson_zero_pct(params, m["tenor_y"].to_numpy()) - m["rate_pct"])
    by_day = m.groupby(["date", "curve_id"])["err_bp"].apply(lambda s: s.abs().max())
    print(f"1. ECB consistency: {len(m):,} published spot rates compared")
    print(f"   days with max |error| > 0.01 bp: {(by_day > 0.01).sum()}")
    print(by_day[by_day > 0.01].round(3).to_string())


def report_pnl_explain(conn: sqlite3.Connection, curve_id: str, window: int) -> None:
    e = pnl_explain(conn, curve_id, window)
    print(f"2. P&L explain ({window}-day rows, {e.days:,} days): R^2 = {e.r2:.4f}; "
          f"residual std EUR {e.residual_std:,.0f} vs P&L std EUR {e.pnl_std:,.0f}")


def main() -> None:
    cfg = load_config()
    with sqlite3.connect(cfg.db) as conn:
        ecb_consistency(conn)
        report_pnl_explain(conn, cfg.pricing_curve, cfg.window)


if __name__ == "__main__":
    main()
