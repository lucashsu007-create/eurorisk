"""Fetch the ECB euro-area yield curve dataset (YC) from the ECB Data Portal SDMX REST API.

Every download that brings new or changed values is stored as a raw CSV file under
``raw_dir/<fetch date>/`` and recorded with its sha256 in ``raw_downloads``. A download whose checksum
is already known, or whose values all equal the stored ones, changes nothing: a repeated update with no
new ECB data adds no rows and no files (idempotent update).

Verified series keys (2026-12-03), dataset YC:
    B.U2.EUR.4F.{G_N_A|G_N_C}.SV_C_YM.{BETA0..BETA3, TAU1, TAU2}   Svensson parameters
    B.U2.EUR.4F.{G_N_A|G_N_C}.SV_C_YM.SR_<tenor>                    spot rates, % cont. comp.
    B.U2.EUR.4F.{G_N_A|G_N_C}.SV_C_YM.PY_<tenor>                    par yields, %
G_N_A = AAA-rated euro area central government bonds; G_N_C = all euro area central government bonds.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path

import pandas as pd
import requests

from eurorisk import db
from eurorisk.config import Config, EcbConfig

log = logging.getLogger(__name__)

GROUPS = ("params", "spot", "par")
PARAM_COLS = ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]
Fetch = Callable[[str, dict], bytes]


# --------------------------------------------------------------------------- keys and tenors


def _tenor_code(years: float) -> str:
    months = round(years * 12)
    y, m = divmod(months, 12)
    return (f"{y}Y" if y else "") + (f"{m}M" if m else "")


def tenor_years(code: str) -> float:
    """'3M' -> 0.25, '10Y' -> 10.0, '1Y6M' -> 1.5."""
    m = re.fullmatch(r"(?:(\d+)Y)?(?:(\d+)M)?", code)
    if not m or not code:
        raise ValueError(f"bad tenor code {code!r}")
    return int(m.group(1) or 0) + int(m.group(2) or 0) / 12


def series_key(cfg: EcbConfig, group: str) -> str:
    if group == "params":
        types = list(cfg.params)
    elif group == "spot":
        types = [f"SR_{_tenor_code(t)}" for t in cfg.spot_tenors_y]
    elif group == "par":
        types = [f"PY_{_tenor_code(t)}" for t in cfg.par_tenors_y]
    else:
        raise ValueError(f"unknown group {group!r}")
    return f"{cfg.key_prefix}.{'+'.join(cfg.curves)}.{cfg.model}.{'+'.join(types)}"


# --------------------------------------------------------------------------- download


def download(
    url: str,
    params: dict,
    *,
    timeout: int,
    retries: int,
    session: requests.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """GET an SDMX CSV.

    The API sometimes answers with an empty body or a 5xx: retry with exponential back-off.
    HTTP 404 ("No Series was returned") means the key matches no series - a configuration error,
    since the 10-day overlap of every query always contains published days - so it fails at once.
    """
    s = session or requests.Session()
    last: object = None
    for attempt in range(retries):
        try:
            r = s.get(url, params=params, headers={"Accept": "text/csv"}, timeout=timeout)
            if r.status_code == 404:
                detail = r.content[:200].decode(errors="replace")
                raise RuntimeError(f"ECB returned 404 for {url}: no series matches this key ({detail})")
            if r.status_code == 200 and r.content.startswith(b"KEY,"):
                return r.content
            last = f"HTTP {r.status_code}, {len(r.content)} bytes"
        except requests.RequestException as exc:  # network error: retry
            last = exc
        if attempt < retries - 1:
            sleep(2**attempt)
    raise RuntimeError(f"ECB download failed after {retries} tries: {url} ({last})")


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def save_raw(content: bytes, raw_dir: Path, fetch_date: date, name: str) -> Path:
    """Write the raw bytes to raw_dir/<fetch_date>/<name>.csv (never overwrite a different file)."""
    folder = raw_dir / fetch_date.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.csv"
    n = 2
    while path.exists() and path.read_bytes() != content:
        path = folder / f"{name}_{n}.csv"
        n += 1
    path.write_bytes(content)
    return path


# --------------------------------------------------------------------------- parse


def parse_csv(content: bytes) -> pd.DataFrame:
    """SDMX CSV -> long frame [date, curve_id, data_type, value]."""
    df = pd.read_csv(
        io.BytesIO(content),
        usecols=["INSTRUMENT_FM", "DATA_TYPE_FM", "TIME_PERIOD", "OBS_VALUE"],
        dtype={"INSTRUMENT_FM": str, "DATA_TYPE_FM": str, "TIME_PERIOD": str},
    )
    df = df.rename(
        columns={
            "INSTRUMENT_FM": "curve_id",
            "DATA_TYPE_FM": "data_type",
            "TIME_PERIOD": "date",
            "OBS_VALUE": "value",
        }
    )
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"])
    return df[["date", "curve_id", "data_type", "value"]].reset_index(drop=True)


def params_wide(long: pd.DataFrame) -> pd.DataFrame:
    """Long -> one row per (date, curve_id) with the 6 Svensson parameters; drop incomplete rows."""
    p = long[long["data_type"].isin([c.upper() for c in PARAM_COLS])]
    wide = p.pivot_table(index=["date", "curve_id"], columns="data_type", values="value", aggfunc="last")
    wide.columns = [c.lower() for c in wide.columns]
    wide = wide.reindex(columns=PARAM_COLS)
    bad = wide.isna().any(axis=1) | (wide["tau1"] <= 0) | (wide["tau2"] <= 0)
    if bad.any():
        log.warning("dropping %d incomplete or invalid parameter rows: %s", bad.sum(),
                    list(wide.index[bad])[:5])
    return wide[~bad].reset_index().sort_values(["date", "curve_id"]).reset_index(drop=True)


def rates_long(long: pd.DataFrame) -> pd.DataFrame:
    """Long -> [date, curve_id, kind ('SR'|'PY'), tenor_y, rate_pct] for published spot/par rates."""
    r = long[long["data_type"].str.match(r"^(SR|PY)_")].copy()
    r["kind"] = r["data_type"].str[:2]
    r["tenor_y"] = r["data_type"].str[3:].map(tenor_years)
    r = r.rename(columns={"value": "rate_pct"})
    return r[["date", "curve_id", "kind", "tenor_y", "rate_pct"]].reset_index(drop=True)


# --------------------------------------------------------------------------- update


def _start_date(cfg: Config, conn: sqlite3.Connection, group: str) -> date:
    last = db.last_date(conn, group)
    if last is None:
        return cfg.ecb.start_date
    return max(cfg.ecb.start_date, last - timedelta(days=cfg.ecb.overlap_days))


def update(
    cfg: Config,
    conn: sqlite3.Connection,
    *,
    fetch: Fetch | None = None,
    today: date | None = None,
) -> dict[str, str]:
    """Fetch new ECB observations for each group and upsert them. Returns a status per group:
    'stored', 'unchanged' (checksum already known) or 'no new data'."""
    today = today or date.today()
    fetch = fetch or partial(download, timeout=cfg.ecb.timeout_s, retries=cfg.ecb.retries)
    status: dict[str, str] = {}
    for group in GROUPS:
        start = _start_date(cfg, conn, group)
        url = f"{cfg.ecb.base_url}/{series_key(cfg.ecb, group)}"
        query = {"startPeriod": start.isoformat(), "detail": "dataonly"}
        content = fetch(url, query)
        if not content:
            status[group] = "no new data"
            continue
        digest = sha256(content)
        if db.checksum_known(conn, digest):
            status[group] = "unchanged"
            continue
        long = parse_csv(content)
        frame = params_wide(long) if group == "params" else rates_long(long)
        changed = (db.count_param_changes(conn, frame) if group == "params"
                   else db.count_rate_changes(conn, frame))
        if changed == 0:  # e.g. the overlap window again: same values, new bytes
            status[group] = "unchanged"
            continue
        path = save_raw(content, cfg.raw_dir, today, f"{group}_from_{start.isoformat()}")
        download_id = db.record_download(
            conn,
            fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
            url=f"{url}?startPeriod={query['startPeriod']}&detail=dataonly",
            group=group,
            path=path.relative_to(cfg.raw_dir).as_posix(),
            sha256=digest,
            n_rows=len(long),
        )
        if group == "params":
            db.upsert_curve_params(conn, frame, source="ecb_api", download_id=download_id)
        else:
            db.upsert_ecb_rates(conn, frame, download_id=download_id)
        conn.commit()
        status[group] = "stored"
        log.info("%s: %d new or changed values from %s (%s)", group, changed, start, path.name)
    return status
