"""EuroRisk dashboard (local tool). Reads the SQLite database only; run `make all` first.

    uv run streamlit run app/dashboard.py

Pick a date: the curve, position values, DV01, key-rate DV01 and durations, VaR history with
exceedances, and the backtest table. EURORISK_DB overrides the database path from config.toml.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from eurorisk.config import load_config
from eurorisk.curve import SvenssonParams, svensson_zero_pct

ACCENT, INK, MUTED, CAUTION, LIGHT = "#1747b8", "#171714", "#66635c", "#c2551a", "#bdb6a9"
EVENTS = {
    "Lehman · 15 Sep 2008": date(2008, 9, 15),
    "“Whatever it takes” · 26 Jul 2012": date(2012, 7, 26),
    "Negative rates · 30 Aug 2019": date(2019, 8, 30),
    "First ECB hike · 21 Jul 2022": date(2022, 7, 21),
}

st.set_page_config(page_title="EuroRisk", layout="wide")


def _db_path() -> Path:
    env = os.environ.get("EURORISK_DB")
    return Path(env) if env else load_config().db


def _q(sql: str, params: tuple = ()) -> pd.DataFrame:
    with sqlite3.connect(_db_path()) as conn:
        return pd.read_sql(sql, conn, params=params)


@st.cache_data(show_spinner=False)
def load_static(db_mtime: float) -> dict[str, pd.DataFrame]:
    return {
        "dates": _q("SELECT DISTINCT date FROM valuations ORDER BY date"),
        "risk": _q("SELECT * FROM risk_results ORDER BY date"),
        "backtest": _q("SELECT * FROM backtest_results"),
        "dropped": _q("SELECT date, curve_id, max_abs_err_bp FROM data_quality WHERE usable = 0"),
    }


def curve_on(d: str, curve_id: str) -> SvenssonParams | None:
    r = _q("SELECT * FROM curve_params WHERE date <= ? AND curve_id = ? ORDER BY date DESC LIMIT 1",
           (d, curve_id))
    return None if r.empty else SvenssonParams.from_row(r.iloc[0])


def eur(x: float, sign: bool = False) -> str:
    return f"{'+' if sign and x > 0 else ''}€{x:,.0f}".replace("€-", "−€")


# --------------------------------------------------------------------------- data
if not _db_path().exists():
    st.error(f"No database at {_db_path()}. Run `make all` first.")
    st.stop()
data = load_static(_db_path().stat().st_mtime)
all_dates = pd.to_datetime(data["dates"]["date"]).dt.date.tolist()
if not all_dates:
    st.error("The database has no valuations. Run `make all`.")
    st.stop()
pricing_curve = load_config().pricing_curve
windows = sorted(data["risk"]["window"].unique().tolist())
main_window = load_config().window if load_config().window in windows else windows[len(windows) // 2]

# --------------------------------------------------------------------------- sidebar
st.sidebar.title("EuroRisk")
st.sidebar.caption("Euro bond + swap portfolio priced off the ECB AAA curve. Synthetic positions.")
if "day" not in st.session_state:
    st.session_state["day"] = all_dates[-1]
for label, d in EVENTS.items():
    if all_dates[0] <= d <= all_dates[-1] and st.sidebar.button(label, width="stretch"):
        st.session_state["day"] = d
if st.sidebar.button("Latest", width="stretch"):
    st.session_state["day"] = all_dates[-1]
picked = st.sidebar.date_input("Date", min_value=all_dates[0], max_value=all_dates[-1], key="day")
window = st.sidebar.radio("VaR window (days)", windows, index=windows.index(main_window), key="window",
                          horizontal=True)
show_gov = st.sidebar.checkbox("Show all-government curve", value=True)
show_prev = st.sidebar.checkbox("Show curve one year earlier", value=True)

# snap to the last data date on or before the pick
idx = max(0, np.searchsorted(np.array(all_dates), picked, side="right") - 1)
day = all_dates[idx]
iso = day.isoformat()

risk_w = data["risk"][data["risk"]["window"] == window]
row = risk_w[risk_w["date"] == iso]
vals = _q("""SELECT v.*, i.kind, i.rate, i.maturity_date, i.notional, i.direction
             FROM valuations v JOIN instruments i USING (instrument_id) WHERE v.date = ?""", (iso,))
kr = _q("SELECT instrument_id, key_tenor_y, kr01 FROM key_rate_risk WHERE date = ?", (iso,))
kr_wide = kr.pivot(index="instrument_id", columns="key_tenor_y", values="kr01")
keys = list(kr_wide.columns)

# --------------------------------------------------------------------------- header
st.title(f"{day:%A %d %B %Y}")
if day != picked:
    st.caption(f"No ECB curve on {picked:%d %b %Y}; showing the last data day before it.")
pv = float(vals["pv"].sum())
dv01 = float(vals["dv01"].sum())
c1, c2, c3, c4 = st.columns(4)
c1.metric("Portfolio value", eur(pv))
c2.metric("DV01 (€ per bp)", eur(dv01, sign=True), help="Loss if every zero rate rises 1 bp.")
if row.empty:
    c3.metric("1-day 99% VaR", "—", help=f"Needs {window} days of history.")
    c4.metric("Next-day P&L", "—")
else:
    r = row.iloc[0]
    scen = f"Scenarios: curve changes ending {r['scenarios_from']} to {r['scenarios_to']}"
    c3.metric("1-day 99% VaR", eur(r["var_99"]), help=scen)
    if pd.isna(r["pnl_next"]):
        c4.metric("Next-day P&L", "—", help="The next day is not in the data yet.")
    else:
        hit = bool(r["exceedance"])
        c4.metric("Next-day P&L", eur(r["pnl_next"], sign=True),
                  delta="exceedance" if hit else "inside VaR", delta_color="inverse" if hit else "off")

# --------------------------------------------------------------------------- curve + key rates
left, right = st.columns([3, 2])
with left:
    st.subheader("Yield curve")
    t = np.linspace(0.25, 30, 240)
    fig = go.Figure()
    if show_prev:
        p_prev = curve_on((day - timedelta(days=365)).isoformat(), pricing_curve)
        if p_prev is not None:
            fig.add_scatter(x=t, y=svensson_zero_pct(p_prev, t), name="AAA one year earlier",
                            line={"color": LIGHT, "width": 2})
    if show_gov:
        p_gov = curve_on(iso, "G_N_C")
        if p_gov is not None:
            fig.add_scatter(x=t, y=svensson_zero_pct(p_gov, t), name="All government",
                            line={"color": MUTED, "width": 2, "dash": "dash"})
    p_today = curve_on(iso, pricing_curve)
    fig.add_scatter(x=t, y=svensson_zero_pct(p_today, t), name="AAA (pricing curve)",
                    line={"color": ACCENT, "width": 3})
    sr = _q("SELECT tenor_y, rate_pct FROM ecb_rates WHERE date = ? AND curve_id = ? AND kind = 'SR'",
            (iso, pricing_curve))
    if not sr.empty:
        fig.add_scatter(x=sr["tenor_y"], y=sr["rate_pct"], mode="markers", name="ECB published spot",
                        marker={"color": "white", "line": {"color": ACCENT, "width": 2}, "size": 8})
    for k in keys:
        fig.add_vline(x=k, line={"color": LIGHT, "dash": "dot", "width": 1})
    fig.update_layout(height=380, margin={"l": 10, "r": 10, "t": 10, "b": 10},
                      xaxis_title="maturity (years)", yaxis_title="zero rate, % (cont. comp.)",
                      legend={"orientation": "h", "y": -0.2})
    st.plotly_chart(fig, width="stretch")
    st.caption("Zero rates rebuilt from the ECB's Svensson parameters (EuroRisk computation). "
               "Circles: the ECB's own published spot rates for the same day.")

with right:
    st.subheader("Where the risk sits")
    port = kr_wide.loc["PORTFOLIO"] if "PORTFOLIO" in kr_wide.index else pd.Series(dtype=float)
    bar = go.Figure(go.Bar(x=[f"{k:g}y" for k in port.index], y=port.values,
                           marker_color=[ACCENT if v >= 0 else CAUTION for v in port.values],
                           text=[f"{v:+,.0f}" for v in port.values], textposition="outside"))
    bar.update_layout(height=320, margin={"l": 10, "r": 10, "t": 10, "b": 10},
                      yaxis_title="key-rate DV01, € per bp")
    st.plotly_chart(bar, width="stretch")
    st.caption(f"The bars add up to the DV01 ({eur(dv01, sign=True)} per bp). "
               "Triangular zero-rate bumps at the key tenors (D8).")

# --------------------------------------------------------------------------- positions
st.subheader("Positions")
pos = vals.set_index("instrument_id").join(kr_wide.drop(index="PORTFOLIO", errors="ignore"))
order = {p.id: n for n, p in enumerate(load_config().positions)}
pos = pos.sort_values("position_id", key=lambda s: s.map(order))


def cells(values, spec: str) -> list[str]:
    """Format numbers as text; a missing value shows as an em dash (st.dataframe prints 'None')."""
    return ["—" if v is None or pd.isna(v) else spec.format(v) for v in values]


is_bond = (pos["kind"] == "bond").to_numpy()
table = pd.DataFrame({
    "Position": pos["position_id"].to_numpy(),
    "Rate %": cells(pos["rate"] * 100, "{:.3f}"),
    "Matures": pos["maturity_date"].to_numpy(),
    "Notional €": cells(pos["notional"], "{:,.0f}"),
    "Value €": cells(pos["pv"], "{:,.0f}"),
    "Clean price": cells(pos["clean_price"], "{:.3f}"),
    "DV01 €/bp": cells(pos["dv01"], "{:+,.0f}"),
    **{f"KR01 {k:g}y": cells(pos[k], "{:+,.0f}") for k in keys},
    **{f"KRD {k:g}y": cells(np.where(is_bond, pos[k] / pos["pv"] * 1e4, np.nan), "{:.2f}") for k in keys},
})
st.dataframe(table, hide_index=True, width="stretch")
st.caption("KR01: key-rate DV01, € per bp. KRD: key-rate duration in years (bonds only; the swap's value "
           "is near 0, so a duration is not meaningful). Bonds priced per 100 for T+2 settlement.")

# --------------------------------------------------------------------------- VaR history
st.subheader(f"Did the VaR hold? {window}-day window")
h = risk_w.dropna(subset=["pnl_next"]).copy()
h["date"] = pd.to_datetime(h["date"])
var_fig = go.Figure()
var_fig.add_bar(x=h["date"], y=h["pnl_next"], name="Next-day P&L", marker_color=LIGHT)
var_fig.add_scatter(x=h["date"], y=-h["var_99"], name="−VaR 99%", line={"color": INK, "width": 1.5})
hits = h[h["exceedance"] == 1]
var_fig.add_scatter(x=hits["date"], y=hits["pnl_next"], mode="markers", name=f"Exceedances ({len(hits)})",
                    marker={"color": CAUTION, "size": 7})
var_fig.add_vline(x=pd.Timestamp(day), line={"color": ACCENT, "width": 2})
var_fig.update_layout(height=380, margin={"l": 10, "r": 10, "t": 10, "b": 10}, bargap=0,
                      yaxis_title="€", legend={"orientation": "h", "y": -0.15},
                      xaxis={"rangeslider": {"visible": True}})
st.plotly_chart(var_fig, width="stretch")

# --------------------------------------------------------------------------- backtest
st.subheader("Backtest by period")
bt = data["backtest"][data["backtest"]["window"] == window].copy()
if bt.empty:
    st.info("No backtest rows for this window.")
else:
    alpha = load_config().alpha

    def verdict(p: float) -> str:
        return f"{p:.4f} reject" if p < alpha else f"{p:.4f} pass"

    show = pd.DataFrame({
        "Period": bt["period"],
        "Dates": bt["start_date"] + " – " + bt["end_date"],
        "Days": bt["n"],
        "Exceed.": bt["x"],
        "Expected": cells(bt["expected"], "{:.1f}"),
        "Kupiec p": [verdict(p) for p in bt["p_pof"]],
        "Christoffersen p": [verdict(p) for p in bt["p_ind"]],
        "Cond. cov. p": [verdict(p) for p in bt["p_cc"]],
    })
    st.dataframe(show, hide_index=True, width="stretch")
    st.caption("Kupiec: is the number of exceedances right for 1%? Christoffersen: do they cluster? "
               f"Conditional coverage: both at once. Reject at the {alpha:.0%} level. "
               "'Common' uses only days where every window has a VaR, so windows compare like with like.")

# --------------------------------------------------------------------------- footer
dropped = data["dropped"][data["dropped"]["curve_id"] == pricing_curve]
if not dropped.empty:
    st.caption("Dropped by the data-quality check (D13): " + ", ".join(
        f"{d} ({e:.1f} bp)" for d, e in zip(dropped["date"], dropped["max_abs_err_bp"], strict=True)))
st.caption("Source: European Central Bank, ECB Data Portal, dataset YC (euro area yield curves). "
           "Zero rates, prices, risk and VaR are EuroRisk computations from the ECB's Svensson parameters. "
           "Single-curve pricing off a government curve; not €STR/OIS. Not investment advice.")
