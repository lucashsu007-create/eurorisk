"""Reproduce the numeric claims in the README from the database (run `make all` first).

    uv run python scripts/checks.py

1. ECB consistency (D13): rebuilt zero rates against every published ECB spot rate.
2. P&L explain: share of the variance of the daily P&L (carry removed) that the key-rate DV01s
   times the key-rate moves explain.
"""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from eurorisk import db
from eurorisk.config import load_config
from eurorisk.curve import SvenssonParams, svensson_zero_pct
from eurorisk.var import zero_grid_history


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


def pnl_explain(conn: sqlite3.Connection, curve_id: str, window: int) -> None:
    r = pd.read_sql("SELECT date, pnl_next, carry FROM risk_results WHERE window = ?", conn,
                    params=(window,)).set_index("date")
    kr = pd.read_sql("SELECT date, key_tenor_y, kr01 FROM key_rate_risk WHERE instrument_id = 'PORTFOLIO'",
                     conn).pivot(index="date", columns="key_tenor_y", values="kr01")
    keys = list(kr.columns)
    kr.columns = [f"kr_{k:g}" for k in keys]
    params = db.read_pricing_params(conn, curve_id)
    z = pd.DataFrame(zero_grid_history(params, np.asarray(keys, dtype=float)), index=params["date"],
                     columns=[f"dz_{k:g}" for k in keys])
    dz_bp = (z.shift(-1) - z) * 1e4  # to the next data date, as the realised P&L
    m = r.join(kr).join(dz_bp).dropna()
    pred = -sum(m[f"kr_{k:g}"] * m[f"dz_{k:g}"] for k in keys)
    act = m["pnl_next"] - m["carry"]
    resid = act - pred
    print(f"2. P&L explain ({window}-day rows, {len(m):,} days): R^2 = {1 - resid.var() / act.var():.4f}; "
          f"residual std EUR {resid.std():,.0f} vs P&L std EUR {act.std():,.0f}")


def main() -> None:
    cfg = load_config()
    with sqlite3.connect(cfg.db) as conn:
        ecb_consistency(conn)
        pnl_explain(conn, cfg.pricing_curve, cfg.window)


if __name__ == "__main__":
    main()
