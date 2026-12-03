"""Command line: one command from raw data to dashboard data.

    eurorisk update   fetch new ECB observations (raw files + checksums), refresh the snapshot
    eurorisk build    rebuild every derived table from the stored curves
    eurorisk all      update, then build (offline: falls back to the committed snapshot)
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import pandas as pd

from eurorisk import db, ecb
from eurorisk.backtest import backtest_table
from eurorisk.build import build_history
from eurorisk.config import DEFAULT_CONFIG, Config, load_config
from eurorisk.quality import apply_exclusions, check_spot_rates, exclusions_to_keep

log = logging.getLogger("eurorisk")


def cmd_update(cfg: Config) -> None:
    with db.connect(cfg.db) as conn:
        if db.last_date(conn, "params") is None:
            n = db.load_snapshot(conn, cfg.snapshot_dir)
            if n:
                log.info("loaded %d parameter rows from the snapshot", n)
        status = ecb.update(cfg, conn)
        for group, s in status.items():
            log.info("update %-6s %s", group, s)
        path = db.export_snapshot(conn, cfg.snapshot_dir)
        log.info("snapshot written: %s", path.relative_to(cfg.snapshot_dir.parent.parent))
        log.info("table counts: %s", db.table_counts(conn))


def cmd_build(cfg: Config) -> None:
    t0 = time.perf_counter()
    with db.connect(cfg.db) as conn:
        params_all = db.read_curve_params(conn)
        if params_all.empty:
            raise SystemExit("build: no curve data; run `eurorisk update` first")
        spot = pd.read_sql("SELECT date, curve_id, tenor_y, rate_pct FROM ecb_rates WHERE kind = 'SR'", conn)
        q = check_spot_rates(params_all, spot, max_error_bp=cfg.max_spot_error_bp)
        unchecked = int(((q["n_compared"] == 0) & (q["curve_id"] == cfg.pricing_curve)).sum())
        inherited = db.read_quality_exclusions(cfg.snapshot_dir)
        if unchecked:
            log.warning("%d %s dates have no published spot rates to check against; the snapshot's "
                        "exclusion list (%d dates) is applied to them", unchecked, cfg.pricing_curve,
                        0 if inherited is None else len(inherited))
        q = apply_exclusions(q, inherited)
        db.replace_rows(conn, "data_quality", q.assign(usable=q["usable"].astype(int)))
        db.export_quality_exclusions(exclusions_to_keep(q, inherited), cfg.snapshot_dir)
        dropped = q[(~q["usable"]) & (q["curve_id"] == cfg.pricing_curve)]["date"].tolist()
        log.info("data quality: %d dates checked, dropped from %s: %s", len(q), cfg.pricing_curve, dropped)

        params = db.read_pricing_params(conn, cfg.pricing_curve)
        tables = build_history(cfg, params)
        tables["backtest_results"] = backtest_table(tables["risk_results"], cfg)
        for name, df in tables.items():
            n = db.replace_rows(conn, name, df)
            log.info("%-16s %7d rows", name, n)
        conn.commit()
    log.info("build finished in %.1f s", time.perf_counter() - t0)


def cmd_all(cfg: Config) -> None:
    try:
        cmd_update(cfg)
    except RuntimeError as exc:  # network down: continue with what is stored / the snapshot
        log.warning("update failed (%s); continuing with stored data", exc)
        with db.connect(cfg.db) as conn:
            if db.last_date(conn, "params") is None:
                db.load_snapshot(conn, cfg.snapshot_dir)
    cmd_build(cfg)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="eurorisk", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["update", "build", "all"])
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    cfg = load_config(args.config)
    {"update": cmd_update, "build": cmd_build, "all": cmd_all}[args.command](cfg)


if __name__ == "__main__":
    main()
