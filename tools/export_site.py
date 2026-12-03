"""Export the website explorer: compact JSON from the database plus the static app files (D14).

    uv run python tools/export_site.py                    # writes site/data/ for the local preview
    uv run python tools/export_site.py --to <site>/public/eurorisk-app
                                                          # synced copy for lucas-hsu.com + SOURCE.txt

The explorer (site/app.js, site/app.css) reads only these files; it computes nothing but the zero
curve from the stored Svensson parameters. Run `make all` first.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from eurorisk import db  # noqa: E402
from eurorisk.analysis import pnl_explain  # noqa: E402
from eurorisk.config import load_config  # noqa: E402

SITE = ROOT / "site"
APP_FILES = ("app.js", "charts.js", "util.js", "app.css")
EVENTS = [
    {"label": "Lehman", "date": "2008-09-15"},
    {"label": "“Whatever it takes”", "date": "2012-07-26"},
    {"label": "Negative rates", "date": "2019-08-30"},
    {"label": "First ECB hike", "date": "2022-07-21"},
]


def _r(x: float | None, nd: int = 0):
    if x is None or pd.isna(x):
        return None
    return int(round(float(x))) if nd == 0 else round(float(x), nd)


def _sig(x: float, digits: int = 6) -> float:
    return float(f"{x:.{digits}g}")


def _dump(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))


def export_data(conn: sqlite3.Connection, out: Path) -> dict:
    cfg = load_config()
    keys = list(cfg.key_tenors_y)

    vals = pd.read_sql(
        "SELECT date, SUM(pv) pv, SUM(dv01) dv01 FROM valuations GROUP BY date ORDER BY date", conn
    )
    dates = vals["date"].tolist()
    kr = (
        pd.read_sql(
            "SELECT date, key_tenor_y, kr01 FROM key_rate_risk WHERE instrument_id = 'PORTFOLIO'", conn
        )
        .pivot(index="date", columns="key_tenor_y", values="kr01")
        .reindex(dates)
    )
    risk = pd.read_sql("SELECT date, window, var_99, pnl_next, carry FROM risk_results", conn)
    series = {
        "dates": dates,
        "pv": [_r(v) for v in vals["pv"]],
        "dv01": [_r(v) for v in vals["dv01"]],
        "kr": {f"{k:g}": [_r(v) for v in kr[k]] for k in keys},
        "var": {},
    }
    main = risk[risk["window"] == cfg.window].set_index("date").reindex(dates)
    series["pnl"] = [_r(v) for v in main["pnl_next"]]
    series["carry"] = [_r(v) for v in main["carry"]]
    for w in cfg.all_windows:
        rw = risk[risk["window"] == w].set_index("date").reindex(dates)
        series["var"][str(w)] = [_r(v) for v in rw["var_99"]]
    _dump(series, out / "series.json")

    # curves: pricing curve on the valuation dates (+ a year of history before), all-government aligned
    params = db.read_curve_params(conn)
    usable = db.read_pricing_params(conn, cfg.pricing_curve)
    curve_dates = usable["date"].tolist()
    cols = ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]
    gov = params[params["curve_id"] == "G_N_C"].set_index("date").reindex(curve_dates)
    curves = {
        "dates": curve_dates,
        cfg.pricing_curve: [[_sig(v) for v in row] for row in usable[cols].to_numpy()],
        "G_N_C": [None if pd.isna(row[0]) else [_sig(v) for v in row] for row in gov[cols].to_numpy()],
    }
    _dump(curves, out / "curves.json")

    # positions per year (loaded on demand by the explorer)
    pos = pd.read_sql(
        """
        SELECT v.date, v.position_id, v.pv, v.dv01, v.clean_price, i.rate, i.maturity_date, i.kind
        FROM valuations v JOIN instruments i USING (instrument_id) ORDER BY v.date""",
        conn,
    )
    krp = pd.read_sql(
        "SELECT date, instrument_id, key_tenor_y, kr01 FROM key_rate_risk WHERE instrument_id != 'PORTFOLIO'",
        conn,
    )
    inst = pd.read_sql("SELECT instrument_id, position_id FROM instruments", conn)
    krp = krp.merge(inst, on="instrument_id").pivot_table(
        index=["date", "position_id"], columns="key_tenor_y", values="kr01"
    )
    krp.columns = [f"kr{k:g}" for k in krp.columns]
    pos = pos.set_index(["date", "position_id"]).join(krp).reset_index()
    order = {p.id: n for n, p in enumerate(cfg.positions)}
    pos = pos.sort_values(
        ["date", "position_id"], key=lambda s: s.map(order) if s.name == "position_id" else s
    )
    for year, g in pos.groupby(pos["date"].str[:4]):
        by_date: dict[str, list] = {}
        for r in g.to_dict("records"):
            by_date.setdefault(r["date"], []).append(
                [
                    r["position_id"],
                    _r(r["rate"] * 100, 3),
                    r["maturity_date"],
                    _r(r["pv"]),
                    _r(r["dv01"]),
                    *[_r(r[f"kr{k:g}"]) for k in keys],
                    _r(r["clean_price"], 3),
                ]
            )
        _dump(by_date, out / "positions" / f"{year}.json")

    bt = pd.read_sql("SELECT * FROM backtest_results ORDER BY window, start_date", conn)
    excluded = pd.read_sql("SELECT date, curve_id, max_abs_err_bp FROM data_quality WHERE usable = 0", conn)
    meta = {
        "as_of": dates[-1],
        "first": dates[0],
        "pricing_curve": cfg.pricing_curve,
        "window": cfg.window,
        "windows": list(cfg.all_windows),
        "confidence": cfg.confidence,
        "alpha": cfg.alpha,
        "key_tenors": keys,
        "position_columns": [
            "position",
            "rate_pct",
            "maturity",
            "pv",
            "dv01",
            *[f"kr{k:g}" for k in keys],
            "clean_price",
        ],
        "positions": [
            {
                "id": p.id,
                "kind": p.kind,
                "tenor_y": p.tenor_y,
                "notional": p.notional,
                "direction": p.direction,
            }
            for p in cfg.positions
        ],
        "backtest": [
            {
                "window": int(r.window),
                "period": r.period,
                "start": r.start_date,
                "end": r.end_date,
                "n": int(r.n),
                "x": int(r.x),
                "expected": round(float(r.expected), 1),
                "p_pof": _sig(r.p_pof, 4),
                "p_ind": _sig(r.p_ind, 4),
                "p_cc": _sig(r.p_cc, 4),
            }
            for r in bt.itertuples()
        ],
        "excluded": [
            {"date": r.date, "curve_id": r.curve_id, "max_abs_err_bp": round(float(r.max_abs_err_bp), 2)}
            for r in excluded.itertuples()
        ],
        "events": EVENTS,
    }
    _dump(meta, out / "meta.json")

    # latest.json: the few numbers the site renders at build time (no-JavaScript fallback, facts)
    last = len(dates) - 1
    main_bt = next(b for b in meta["backtest"] if b["window"] == cfg.window and b["period"] == "Full")
    latest = {
        "date": dates[last],
        "pv": series["pv"][last],
        "dv01": series["dv01"][last],
        "kr": {k: v[last] for k, v in series["kr"].items()},
        "var": series["var"][str(cfg.window)][last],
        "window": cfg.window,
        "backtest_full": main_bt,
        "days": len(curve_dates),
        "first_date": curve_dates[0],
        "excluded": meta["excluded"],
        "pnl_explain_r2": round(pnl_explain(conn, cfg.pricing_curve, cfg.window).r2, 4),
    }
    _dump(latest, out / "latest.json")
    return meta


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def sync(target: Path, data_dir: Path, allow_dirty: bool) -> None:
    dirty = _git("status", "--porcelain", "--", "src", "site", "tools", "config.toml")
    if dirty and not allow_dirty:
        raise SystemExit(f"refusing to sync from a dirty tree (commit first):\n{dirty}")
    commit = _git("rev-parse", "HEAD")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for name in APP_FILES:
        shutil.copy2(SITE / name, target / name)
    shutil.copytree(data_dir, target / "data")
    files = sorted(p for p in target.rglob("*") if p.is_file())
    digest = hashlib.sha256()
    for p in files:
        digest.update(p.relative_to(target).as_posix().encode())
        digest.update(p.read_bytes())
    total = sum(p.stat().st_size for p in files)
    (target / "SOURCE.txt").write_text(
        "EuroRisk explorer: a synchronized copy of site/ from the eurorisk repository.\n"
        "Do not edit these files here. Change eurorisk, then run:\n"
        "    uv run python tools/export_site.py --to <site>/public/eurorisk-app\n\n"
        f"source commit: {commit}{' (dirty)' if dirty else ''}\n"
        f"exported: {datetime.now(UTC).isoformat(timespec='seconds')}\n"
        f"files: {len(files)}, bytes: {total:,}\n"
        f"content sha256: {digest.hexdigest()}\n"
        "Source: European Central Bank, ECB Data Portal, dataset YC. Prices, risk and VaR are EuroRisk\n"
        "computations from the ECB's Svensson parameters; synthetic positions.\n"
    )
    print(f"synced {len(files)} files ({total:,} bytes) to {target} from {commit[:7]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to", type=Path, help="site folder to write (e.g. <site>/public/eurorisk-app)")
    ap.add_argument("--allow-dirty", action="store_true", help="sync from uncommitted code (marked dirty)")
    args = ap.parse_args()
    cfg = load_config()
    data_dir = SITE / "data"
    with sqlite3.connect(cfg.db) as conn:
        meta = export_data(conn, data_dir)
    size = sum(p.stat().st_size for p in data_dir.rglob("*") if p.is_file())
    print(f"exported data as of {meta['as_of']} to {data_dir} ({size:,} bytes)")
    if args.to:
        sync(args.to.resolve(), data_dir, args.allow_dirty)


if __name__ == "__main__":
    main()
