"""Read-only analyses of the built database, shared by scripts/checks.py and tools/export_site.py."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np
import pandas as pd

from eurorisk import db
from eurorisk.var import zero_grid_history


@dataclass(frozen=True)
class PnlExplain:
    days: int
    r2: float
    residual_std: float
    pnl_std: float


def pnl_explain(conn: sqlite3.Connection, curve_id: str, window: int) -> PnlExplain:
    """How much of the daily P&L (carry removed) the key-rate DV01s times the key-rate moves explain."""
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
    return PnlExplain(len(m), float(1 - resid.var() / act.var()), float(resid.std()), float(act.std()))
