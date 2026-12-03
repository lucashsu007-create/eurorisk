"""SQLite schema and data access.

Source tables (raw_downloads, curve_params, ecb_rates) are only ever upserted.
Derived tables are emptied and rebuilt by ``eurorisk build``.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

PARAM_COLS = ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]
SNAPSHOT_FILE = "curve_params.csv"
EXCLUSIONS_FILE = "quality_exclusions.csv"  # D13 list, committed with the snapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_downloads (
    download_id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at  TEXT NOT NULL,           -- UTC ISO timestamp
    url         TEXT NOT NULL,
    group_name  TEXT NOT NULL,           -- params | spot | par
    path        TEXT NOT NULL,           -- relative to raw_dir: <fetch date>/<file>.csv
    sha256      TEXT NOT NULL UNIQUE,
    n_rows      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS curve_params (
    date        TEXT NOT NULL,           -- ISO date, ECB observation date
    curve_id    TEXT NOT NULL,           -- G_N_A (AAA) | G_N_C (all government)
    beta0       REAL NOT NULL,           -- percent
    beta1       REAL NOT NULL,
    beta2       REAL NOT NULL,
    beta3       REAL NOT NULL,
    tau1        REAL NOT NULL CHECK (tau1 > 0),   -- years
    tau2        REAL NOT NULL CHECK (tau2 > 0),
    source      TEXT NOT NULL CHECK (source IN ('ecb_api', 'snapshot')),
    download_id INTEGER REFERENCES raw_downloads(download_id),
    PRIMARY KEY (date, curve_id)
);

CREATE TABLE IF NOT EXISTS ecb_rates (    -- published rates, used for validation only
    date        TEXT NOT NULL,
    curve_id    TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('SR', 'PY')),   -- spot rate | par yield
    tenor_y     REAL NOT NULL,
    rate_pct    REAL NOT NULL,
    download_id INTEGER REFERENCES raw_downloads(download_id),
    PRIMARY KEY (date, curve_id, kind, tenor_y)
);

-- Derived tables: emptied and rebuilt by `eurorisk build`.

CREATE TABLE IF NOT EXISTS data_quality (  -- D13
    date           TEXT NOT NULL,
    curve_id       TEXT NOT NULL,
    n_compared     INTEGER NOT NULL,       -- published spot rates compared
    max_abs_err_bp REAL,                   -- NULL when nothing to compare
    usable         INTEGER NOT NULL,       -- 1 = used for pricing
    PRIMARY KEY (date, curve_id)
);

CREATE TABLE IF NOT EXISTS instruments (   -- every instrument struck at a roll date (D3)
    instrument_id TEXT PRIMARY KEY,        -- <position>_<trade date>
    position_id   TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('bond', 'swap')),
    notional      REAL NOT NULL,
    rate          REAL NOT NULL,           -- bond coupon / swap fixed rate, decimal
    float_fixing  REAL,                    -- swap: first 6M fixing, decimal
    trade_date    TEXT,
    start_date    TEXT NOT NULL,           -- bond issue (settlement) / swap spot start
    maturity_date TEXT NOT NULL,
    direction     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    date          TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    quantity      REAL NOT NULL,
    PRIMARY KEY (date, instrument_id)
);

CREATE TABLE IF NOT EXISTS valuations (    -- EUR; prices per 100 at T+2 settlement
    date          TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    position_id   TEXT NOT NULL,
    pv            REAL NOT NULL,
    dirty_price   REAL,
    clean_price   REAL,
    accrued       REAL,
    dv01          REAL NOT NULL,           -- EUR per bp, > 0 = loses when rates rise
    PRIMARY KEY (date, instrument_id)
);

CREATE TABLE IF NOT EXISTS key_rate_risk (  -- D8; instrument_id 'PORTFOLIO' = sum
    date          TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    key_tenor_y   REAL NOT NULL,
    kr01          REAL NOT NULL,
    PRIMARY KEY (date, instrument_id, key_tenor_y)
);

CREATE TABLE IF NOT EXISTS risk_results (   -- one row per date and VaR window
    date           TEXT NOT NULL,
    window         INTEGER NOT NULL,
    portfolio_pv   REAL NOT NULL,
    dv01           REAL NOT NULL,
    var_99         REAL NOT NULL,          -- positive loss, EUR
    carry          REAL NOT NULL,          -- scenario P&L with no curve move
    pnl_next       REAL,                   -- realised next-day P&L (NULL on the last date)
    exceedance     INTEGER,                -- 1 if pnl_next < -var_99
    scenarios_from TEXT NOT NULL,          -- end date of the oldest curve change used
    scenarios_to   TEXT NOT NULL,          -- end date of the newest one (= date: no look-ahead)
    PRIMARY KEY (date, window)
);

CREATE TABLE IF NOT EXISTS backtest_results (
    window     INTEGER NOT NULL,
    period     TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date   TEXT NOT NULL,
    n          INTEGER NOT NULL,
    x          INTEGER NOT NULL,
    expected   REAL NOT NULL,
    lr_pof     REAL NOT NULL,
    p_pof      REAL NOT NULL,
    lr_ind     REAL NOT NULL,
    p_ind      REAL NOT NULL,
    lr_cc      REAL NOT NULL,
    p_cc       REAL NOT NULL,
    PRIMARY KEY (window, period)
);
"""

DERIVED_TABLES = ("data_quality", "instruments", "positions", "valuations", "key_rate_risk",
                  "risk_results", "backtest_results")

SOURCE_TABLES = ("raw_downloads", "curve_params", "ecb_rates")


def replace_rows(conn: sqlite3.Connection, table: str, df: pd.DataFrame) -> int:
    """Empty a derived table and insert the frame (columns must match table columns)."""
    cols = list(df.columns)
    conn.execute(f"DELETE FROM {table}")  # noqa: S608 - table names are internal constants
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"  # noqa: S608
    records = [tuple(None if pd.isna(v) else v for v in row) for row in df.itertuples(index=False)]
    conn.executemany(sql, records)
    return len(records)


def read_pricing_params(conn: sqlite3.Connection, curve_id: str) -> pd.DataFrame:
    """Svensson parameters for the dates that passed the data-quality check (D13)."""
    return pd.read_sql(
        "SELECT p.date, p.curve_id, " + ", ".join(f"p.{c}" for c in PARAM_COLS) + " "
        "FROM curve_params p LEFT JOIN data_quality q USING (date, curve_id) "
        "WHERE p.curve_id = ? AND COALESCE(q.usable, 1) = 1 ORDER BY p.date",
        conn,
        params=(curve_id,),
    )


@contextmanager
def connect(path: Path | str) -> Iterator[sqlite3.Connection]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {
        n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]  # noqa: S608 - names from sqlite
        for n in names
        if not n.startswith("sqlite_")
    }


# --------------------------------------------------------------------------- source tables


def last_date(conn: sqlite3.Connection, group: str) -> date | None:
    if group == "params":
        row = conn.execute("SELECT MAX(date) FROM curve_params").fetchone()
    else:
        kind = {"spot": "SR", "par": "PY"}[group]
        row = conn.execute("SELECT MAX(date) FROM ecb_rates WHERE kind = ?", (kind,)).fetchone()
    return date.fromisoformat(row[0]) if row and row[0] else None


def checksum_known(conn: sqlite3.Connection, digest: str) -> bool:
    return conn.execute("SELECT 1 FROM raw_downloads WHERE sha256 = ?", (digest,)).fetchone() is not None


def record_download(
    conn: sqlite3.Connection,
    *,
    fetched_at: str,
    url: str,
    group: str,
    path: str,
    sha256: str,
    n_rows: int,
) -> int:
    cur = conn.execute(
        "INSERT INTO raw_downloads (fetched_at, url, group_name, path, sha256, n_rows) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (fetched_at, url, group, path, sha256, n_rows),
    )
    return int(cur.lastrowid)


def upsert_curve_params(
    conn: sqlite3.Connection, wide: pd.DataFrame, *, source: str, download_id: int | None
) -> int:
    rows = [
        (r.date, r.curve_id, r.beta0, r.beta1, r.beta2, r.beta3, r.tau1, r.tau2, source, download_id)
        for r in wide.itertuples(index=False)
    ]
    conn.executemany(
        """INSERT INTO curve_params
               (date, curve_id, beta0, beta1, beta2, beta3, tau1, tau2, source, download_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (date, curve_id) DO UPDATE SET
               beta0 = excluded.beta0, beta1 = excluded.beta1, beta2 = excluded.beta2,
               beta3 = excluded.beta3, tau1 = excluded.tau1, tau2 = excluded.tau2,
               source = excluded.source, download_id = excluded.download_id""",
        rows,
    )
    return len(rows)


def upsert_ecb_rates(conn: sqlite3.Connection, rates: pd.DataFrame, *, download_id: int | None) -> int:
    rows = [
        (r.date, r.curve_id, r.kind, float(r.tenor_y), float(r.rate_pct), download_id)
        for r in rates.itertuples(index=False)
    ]
    conn.executemany(
        """INSERT INTO ecb_rates (date, curve_id, kind, tenor_y, rate_pct, download_id)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (date, curve_id, kind, tenor_y) DO UPDATE SET
               rate_pct = excluded.rate_pct, download_id = excluded.download_id""",
        rows,
    )
    return len(rows)


def count_param_changes(conn: sqlite3.Connection, wide: pd.DataFrame) -> int:
    """Rows of ``wide`` that are new or differ from the stored Svensson parameters."""
    if wide.empty:
        return 0
    old = pd.read_sql("SELECT date, curve_id, " + ", ".join(PARAM_COLS) + " FROM curve_params "
                      "WHERE date >= ?", conn, params=(wide["date"].min(),))
    m = wide.merge(old, on=["date", "curve_id"], how="left", suffixes=("", "_old"))
    same = np.ones(len(m), dtype=bool)
    for c in PARAM_COLS:
        same &= (m[c] == m[f"{c}_old"]).to_numpy()
    return int((~same).sum())


def count_rate_changes(conn: sqlite3.Connection, rates: pd.DataFrame) -> int:
    """Rows of ``rates`` that are new or differ from the stored published rates."""
    if rates.empty:
        return 0
    old = pd.read_sql("SELECT date, curve_id, kind, tenor_y, rate_pct AS old FROM ecb_rates WHERE date >= ?",
                      conn, params=(rates["date"].min(),))
    m = rates.merge(old, on=["date", "curve_id", "kind", "tenor_y"], how="left")
    return int((m["rate_pct"] != m["old"]).sum())


def read_curve_params(conn: sqlite3.Connection, curve_id: str | None = None) -> pd.DataFrame:
    sql = "SELECT date, curve_id, " + ", ".join(PARAM_COLS) + " FROM curve_params"
    args: tuple = ()
    if curve_id:
        sql += " WHERE curve_id = ?"
        args = (curve_id,)
    return pd.read_sql(sql + " ORDER BY date, curve_id", conn, params=args)


def read_ecb_rates(conn: sqlite3.Connection, curve_id: str, kind: str) -> pd.DataFrame:
    return pd.read_sql(
        "SELECT date, tenor_y, rate_pct FROM ecb_rates WHERE curve_id = ? AND kind = ? "
        "ORDER BY date, tenor_y",
        conn,
        params=(curve_id, kind),
    )


# --------------------------------------------------------------------------- snapshot (D11)


def export_snapshot(conn: sqlite3.Connection, snapshot_dir: Path) -> Path:
    """Write all Svensson parameters to a deterministic CSV (sorted, full float precision)."""
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    path = snapshot_dir / SNAPSHOT_FILE
    read_curve_params(conn).to_csv(path, index=False, float_format="%.17g", lineterminator="\n")
    return path


def load_snapshot(conn: sqlite3.Connection, snapshot_dir: Path) -> int:
    path = snapshot_dir / SNAPSHOT_FILE
    if not path.exists():
        return 0
    wide = pd.read_csv(path, dtype={"date": str, "curve_id": str})
    n = upsert_curve_params(conn, wide, source="snapshot", download_id=None)
    conn.commit()
    return n


def export_quality_exclusions(excl: pd.DataFrame, snapshot_dir: Path) -> Path:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    path = snapshot_dir / EXCLUSIONS_FILE
    excl[["date", "curve_id", "max_abs_err_bp"]].to_csv(path, index=False, float_format="%.6f",
                                                        lineterminator="\n")
    return path


def read_quality_exclusions(snapshot_dir: Path) -> pd.DataFrame | None:
    path = snapshot_dir / EXCLUSIONS_FILE
    if not path.exists():
        return None
    return pd.read_csv(path, dtype={"date": str, "curve_id": str})
