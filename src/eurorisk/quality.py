"""Daily data-quality check (D13).

For each (date, curve) the rebuilt Svensson zero rates are compared with the spot rates the ECB
publishes for the same day. A date whose largest error exceeds ``max_spot_error_bp`` is not used
for pricing. A date with no published rates to compare (for example, a snapshot-only database)
cannot be checked and stays usable.
"""

from __future__ import annotations

import pandas as pd

from eurorisk.curve import SvenssonParams, svensson_zero_pct

KEYS = ["date", "curve_id"]


def check_spot_rates(params: pd.DataFrame, spot: pd.DataFrame, *, max_error_bp: float) -> pd.DataFrame:
    """Return [date, curve_id, n_compared, max_abs_err_bp, usable], one row per parameter row."""
    m = spot.merge(params, on=KEYS, how="inner")
    p = SvenssonParams(*(m[c].to_numpy() for c in ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]))
    m["abs_err_bp"] = (100.0 * (svensson_zero_pct(p, m["tenor_y"].to_numpy()) - m["rate_pct"])).abs()
    agg = m.groupby(KEYS).agg(n_compared=("abs_err_bp", "size"), max_abs_err_bp=("abs_err_bp", "max"))
    out = params[KEYS].merge(agg.reset_index(), on=KEYS, how="left")
    out["n_compared"] = out["n_compared"].fillna(0).astype(int)
    out["usable"] = (out["n_compared"] == 0) | (out["max_abs_err_bp"] <= max_error_bp)
    return out.reset_index(drop=True)
