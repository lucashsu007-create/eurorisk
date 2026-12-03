"""Command line: one command from raw data to dashboard data.

    eurorisk update   fetch new ECB observations (raw files + checksums), refresh the snapshot
    eurorisk build    rebuild every derived table from the stored curves
    eurorisk all      update, then build (offline: falls back to the committed snapshot)
"""

from __future__ import annotations

import argparse
import logging
import sys

from eurorisk import db, ecb
from eurorisk.config import DEFAULT_CONFIG, Config, load_config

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
    raise SystemExit("build: not implemented yet")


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
