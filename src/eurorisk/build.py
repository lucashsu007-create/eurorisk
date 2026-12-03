"""Build every derived table from a history of Svensson parameters (pure function, no database).

For each data date t, from the first roll date on:
  1. the held instruments (monthly roll, D3) are valued on the curve of t: PV, DV01, key-rate DV01;
  2. the realised next-day P&L: the same instruments on the next data date and its curve, plus any cash
     paid in between (D9: includes carry);
  3. the historical VaR for each window W whose last W daily curve changes all end on or before t.
The VaR at t never reads a curve after t; the realised P&L at t is the outcome it is tested against.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date

import numpy as np
import pandas as pd

from eurorisk import dates as dt
from eurorisk.config import Config
from eurorisk.curve import Curve, SvenssonParams
from eurorisk.instruments import FixedBond, IRSwap
from eurorisk.portfolio import cash_between, flow_table, roll_dates, stacked_flows, strike, value_held
from eurorisk.var import interp_matrix, pv_stacked, var_from_pnl, zero_grid_history


def _instrument_row(i) -> dict:
    if isinstance(i, FixedBond):
        return {"instrument_id": i.instrument_id, "position_id": i.position_id, "kind": "bond",
                "notional": i.notional, "rate": i.coupon, "float_fixing": None,
                "trade_date": None, "start_date": i.issue_date.isoformat(),
                "maturity_date": i.maturity_date.isoformat(), "direction": "long"}
    assert isinstance(i, IRSwap)
    return {"instrument_id": i.instrument_id, "position_id": i.position_id, "kind": "swap",
            "notional": i.notional, "rate": i.fixed_rate, "float_fixing": i.first_fixing,
            "trade_date": i.trade_date.isoformat(), "start_date": i.start_date.isoformat(),
            "maturity_date": i.maturity_date.isoformat(), "direction": i.direction}


def _bond_quote(
    bond: FixedBond, held, t: date, curve: Curve, settlement_days: int
) -> tuple[float, float, float]:
    settle = dt.add_business_days(t, settlement_days)
    t_ord, s_ord = t.toordinal(), settle.toordinal()
    live = held.pay_ord > s_ord
    tau = (held.pay_ord[live] - t_ord) / 365.0
    dirty = 100.0 * float(held.amount[live] @ curve.df(tau)) / float(curve.df((s_ord - t_ord) / 365.0))
    dirty /= bond.notional
    accrued = 100.0 * bond.accrued(settle) / bond.notional
    return dirty, accrued, dirty - accrued


def build_history(cfg: Config, params: pd.DataFrame) -> dict[str, pd.DataFrame]:
    params = params.sort_values("date").reset_index(drop=True)
    dates = [date.fromisoformat(d) for d in params["date"]]
    curves = [Curve(SvenssonParams.from_row(r)) for r in params.itertuples()]
    grid = np.asarray(cfg.scenario_grid_y, dtype=float)
    dz = np.diff(zero_grid_history(params, grid), axis=0)  # row j: change from dates[j] to dates[j+1]
    windows = cfg.all_windows
    w_max = max(windows)
    keys = cfg.key_tenors_y

    rolls = roll_dates(dates, cfg.roll)
    roll_index = {d: i for i, d in enumerate(dates)}
    held_by_roll = {r: [flow_table(x) for x in strike(cfg, r, curves[roll_index[r]])] for r in rolls}

    inst_rows, pos_rows, val_rows, kr_rows, risk_rows = [], [], [], [], []
    for held in held_by_roll.values():
        inst_rows += [_instrument_row(h.instrument) for h in held]

    first = roll_index[rolls[0]]
    for i in range(first, len(dates)):
        t, curve = dates[i], curves[i]
        held = held_by_roll[rolls[bisect_right(rolls, t) - 1]]
        v = value_held(held, t, curve, keys)
        pv_t = float(v.pv.sum())
        iso = t.isoformat()
        for h, pv, dv01, kr in zip(held, v.pv, v.dv01, v.kr01, strict=True):
            iid = h.instrument.instrument_id
            pos_rows.append({"date": iso, "instrument_id": iid, "quantity": 1.0})
            dirty = accrued = clean = None
            if isinstance(h.instrument, FixedBond):
                settle_days = cfg.conventions.settlement_days
                dirty, accrued, clean = _bond_quote(h.instrument, h, t, curve, settle_days)
            val_rows.append({"date": iso, "instrument_id": iid, "position_id": h.instrument.position_id,
                             "pv": pv, "dirty_price": dirty, "clean_price": clean, "accrued": accrued,
                             "dv01": dv01})
            kr_rows += [{"date": iso, "instrument_id": iid, "key_tenor_y": k, "kr01": float(x)}
                        for k, x in zip(keys, kr, strict=True)]
        kr_rows += [{"date": iso, "instrument_id": "PORTFOLIO", "key_tenor_y": k, "kr01": float(x)}
                    for k, x in zip(keys, v.kr01.sum(axis=0), strict=True)]

        # realised next-day P&L, held instruments fixed (D9: valued on the next date, cash added back)
        pnl_next = None
        if i + 1 < len(dates):
            t1 = dates[i + 1] if cfg.carry else t
            tau1, amt1 = stacked_flows(held, t1)
            pnl_next = float(pv_stacked(curves[i + 1], tau1, amt1)[0]) + cash_between(held, t, t1) - pv_t

        # scenarios: the last min(i, w_max) daily changes, all ending on or before t
        n_avail = min(i, w_max)
        age = dt.add_business_days(t, 1) if cfg.carry else t
        tau_a, amt_a = stacked_flows(held, age)
        cash_a = cash_between(held, t, age)
        carry = float(pv_stacked(curve, tau_a, amt_a)[0]) + cash_a - pv_t
        scen_pnl = None
        if n_avail:
            shifts = dz[i - n_avail:i] @ interp_matrix(grid, tau_a).T
            scen_pnl = pv_stacked(curve, tau_a, amt_a, shifts) + cash_a - pv_t

        for w in windows:
            if scen_pnl is None or n_avail < w:
                continue
            var = var_from_pnl(scen_pnl[-w:], cfg.confidence)
            risk_rows.append({
                "date": iso, "window": w, "portfolio_pv": pv_t, "dv01": float(v.dv01.sum()),
                "var_99": var, "carry": carry, "pnl_next": pnl_next,
                "exceedance": None if pnl_next is None else int(pnl_next < -var),
                "scenarios_from": dates[i - w + 1].isoformat(), "scenarios_to": iso,
            })

    return {
        "instruments": pd.DataFrame(inst_rows),
        "positions": pd.DataFrame(pos_rows),
        "valuations": pd.DataFrame(val_rows),
        "key_rate_risk": pd.DataFrame(kr_rows),
        "risk_results": pd.DataFrame(risk_rows),
    }
