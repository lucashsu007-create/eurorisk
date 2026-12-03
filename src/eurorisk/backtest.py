"""VaR backtests: Kupiec proportion of failures and Christoffersen independence.

Kupiec (1995): does the number of exceedances x in n days fit the target rate p?
    LR_pof = -2 ln[(1-p)^(n-x) p^x] + 2 ln[(1-x/n)^(n-x) (x/n)^x]  ~ chi2(1)
Christoffersen (1998): are exceedances independent from one day to the next (no clusters)?
    With transition counts n_ij (state i yesterday -> j today), pi01 = n01/(n00+n01),
    pi11 = n11/(n10+n11), pi = (n01+n11)/(n00+n01+n10+n11):
    LR_ind = -2 ln[(1-pi)^(n00+n10) pi^(n01+n11)]
             + 2 ln[(1-pi01)^n00 pi01^n01 (1-pi11)^n10 pi11^n11]  ~ chi2(1)
    LR_cc = LR_pof + LR_ind ~ chi2(2) (conditional coverage).
0 x ln 0 is taken as 0 (scipy.special.xlogy).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import xlog1py, xlogy

from eurorisk.config import Config


def _loglik(n_no: float, n_yes: float, prob: float) -> float:
    return float(xlog1py(n_no, -prob) + xlogy(n_yes, prob))


def kupiec(n: int, x: int, p: float) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    lr = -2.0 * (_loglik(n - x, x, p) - _loglik(n - x, x, x / n))
    lr = max(lr, 0.0)
    return lr, float(stats.chi2.sf(lr, 1))


@dataclass(frozen=True)
class ChristoffersenResult:
    n00: int
    n01: int
    n10: int
    n11: int
    lr_ind: float
    p_ind: float


def christoffersen(hits: np.ndarray) -> ChristoffersenResult:
    h = np.asarray(hits, dtype=bool)
    prev, cur = h[:-1], h[1:]
    n00 = int(np.sum(~prev & ~cur))
    n01 = int(np.sum(~prev & cur))
    n10 = int(np.sum(prev & ~cur))
    n11 = int(np.sum(prev & cur))
    total = n00 + n01 + n10 + n11
    if n01 + n11 == 0 or total == 0:
        return ChristoffersenResult(n00, n01, n10, n11, 0.0, 1.0)
    pi = (n01 + n11) / total
    pi01 = n01 / (n00 + n01) if n00 + n01 else 0.0
    pi11 = n11 / (n10 + n11) if n10 + n11 else 0.0
    l0 = _loglik(n00 + n10, n01 + n11, pi)
    l1 = _loglik(n00, n01, pi01) + _loglik(n10, n11, pi11)
    lr = max(-2.0 * (l0 - l1), 0.0)
    return ChristoffersenResult(n00, n01, n10, n11, lr, float(stats.chi2.sf(lr, 1)))


def backtest_table(risk: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """One row per (window, period): n, exceedances, expected, Kupiec, Christoffersen, conditional coverage.

    Periods: 'Full' (all days with a VaR and a next-day P&L for that window), each configured
    sub-period, and 'Common' (days where every window has a VaR, so windows compare like with like).
    """
    p = 1.0 - cfg.confidence
    r = risk.dropna(subset=["var_99", "pnl_next"]).copy()
    r["date"] = pd.to_datetime(r["date"])
    common_start = r.groupby("window")["date"].min().max()
    rows = []
    for w in cfg.all_windows:
        rw = r[r["window"] == w].sort_values("date")
        if rw.empty:
            continue
        periods = [("Full", rw["date"].min(), rw["date"].max()), ("Common", common_start, rw["date"].max())]
        periods += [(pr.name, pd.Timestamp(pr.start), pd.Timestamp(pr.end)) for pr in cfg.periods]
        for name, start, end in periods:
            sub = rw[(rw["date"] >= start) & (rw["date"] <= end)]
            if sub.empty:
                continue
            hits = sub["exceedance"].to_numpy(dtype=bool)
            n, x = len(hits), int(hits.sum())
            lr_pof, p_pof = kupiec(n, x, p)
            ch = christoffersen(hits)
            lr_cc = lr_pof + ch.lr_ind
            rows.append({
                "window": w, "period": name,
                "start_date": sub["date"].min().date().isoformat(),
                "end_date": sub["date"].max().date().isoformat(),
                "n": n, "x": x, "expected": n * p,
                "lr_pof": lr_pof, "p_pof": p_pof,
                "lr_ind": ch.lr_ind, "p_ind": ch.p_ind,
                "lr_cc": lr_cc, "p_cc": float(stats.chi2.sf(lr_cc, 2)),
            })
    return pd.DataFrame(rows)
