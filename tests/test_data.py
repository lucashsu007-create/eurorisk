"""Data layer: parse ECB CSV, store raw files with checksums, idempotent update, snapshot round trip."""

from __future__ import annotations

from datetime import date
from urllib.parse import unquote

import pandas as pd
import pytest

from eurorisk import db, ecb

PARAM_COLS = ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]


def _fake_fetch_from(sample: bytes):
    """Return a fetcher that serves the fixture rows whose DATA_TYPE_FM appears in the requested key."""
    header, *rows = sample.decode().splitlines()
    calls = []

    def fetch(url: str, params: dict) -> bytes:
        calls.append((url, dict(params)))
        key = unquote(url.rsplit("/", 1)[1])
        types = set(key.split(".")[-1].split("+"))
        keep = [r for r in rows if r.split(",")[7] in types]
        return ("\n".join([header, *keep]) + "\n").encode()

    fetch.calls = calls
    return fetch


def test_series_keys_match_verified_ecb_keys(cfg):
    assert (
        ecb.series_key(cfg.ecb, "params")
        == "B.U2.EUR.4F.G_N_A+G_N_C.SV_C_YM.BETA0+BETA1+BETA2+BETA3+TAU1+TAU2"
    )
    assert ecb.series_key(cfg.ecb, "spot").endswith(".SV_C_YM.SR_1Y+SR_2Y+SR_5Y+SR_10Y+SR_20Y+SR_30Y")
    assert ecb.series_key(cfg.ecb, "par").endswith(".SV_C_YM.PY_2Y+PY_5Y+PY_10Y+PY_30Y")


@pytest.mark.parametrize("code,years", [("3M", 0.25), ("1Y", 1.0), ("10Y", 10.0), ("1Y6M", 1.5)])
def test_tenor_years(code, years):
    assert ecb.tenor_years(code) == years


def test_parse_fixture(ecb_sample_long):
    assert len(ecb_sample_long) == 170
    assert set(ecb_sample_long.columns) == {"date", "curve_id", "data_type", "value"}
    wide = ecb.params_wide(ecb_sample_long)
    assert len(wide) == 10  # 5 dates x 2 curves
    assert wide[PARAM_COLS].notna().all().all()
    rates = ecb.rates_long(ecb_sample_long)
    assert set(rates["kind"]) == {"SR", "PY"}
    assert len(rates) == 5 * 2 * (7 + 4)


def test_params_wide_drops_incomplete_dates(ecb_sample_long):
    broken = ecb_sample_long[
        ~((ecb_sample_long["date"] == "2012-07-26") & (ecb_sample_long["data_type"] == "TAU2"))
    ]
    wide = ecb.params_wide(broken)
    assert "2012-07-26" not in set(wide["date"])
    assert len(wide) == 8


def test_update_twice_is_idempotent(cfg, ecb_sample_bytes):
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        first = ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        counts1 = db.table_counts(conn)
        files1 = sorted(p.name for p in cfg.raw_dir.rglob("*.csv"))
        second = ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        counts2 = db.table_counts(conn)
        files2 = sorted(p.name for p in cfg.raw_dir.rglob("*.csv"))

    assert counts1["curve_params"] == 10
    assert counts1["ecb_rates"] == 5 * 2 * (6 + 4)  # config asks SR 1Y..30Y (no 3M) and 4 PY
    assert counts1["raw_downloads"] == 3
    assert counts2 == counts1
    assert files2 == files1
    assert set(first.values()) == {"stored"}
    assert set(second.values()) == {"unchanged"}


def test_update_starts_from_last_date_minus_overlap(cfg, ecb_sample_bytes):
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        fetch.calls.clear()
        ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 4))
    starts = {p["startPeriod"] for _, p in fetch.calls}
    assert starts == {"2026-11-22"}  # 2026-12-02 minus 10 days


def test_raw_rows_record_checksum_and_file(cfg, ecb_sample_bytes):
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        raw = pd.read_sql("SELECT * FROM raw_downloads", conn)
    for row in raw.itertuples():
        path = cfg.raw_dir / row.path
        assert path.exists()
        assert ecb.sha256(path.read_bytes()) == row.sha256
        assert row.path.startswith("2026-12-03/")


def test_download_retries_then_succeeds():
    class Resp:
        def __init__(self, code, content):
            self.status_code, self.content = code, content

    class Session:
        def __init__(self):
            self.replies = [Resp(200, b""), Resp(503, b"busy"), Resp(200, b"KEY,FREQ\n")]

        def get(self, *a, **k):
            return self.replies.pop(0)

    out = ecb.download("u", {}, timeout=1, retries=3, session=Session(), sleep=lambda s: None)
    assert out == b"KEY,FREQ\n"


def test_download_404_means_no_new_data():
    class Session:
        def get(self, *a, **k):
            return type("R", (), {"status_code": 404, "content": b"No Results Found"})()

    assert ecb.download("u", {}, timeout=1, retries=3, session=Session(), sleep=lambda s: None) == b""


def test_download_gives_up_after_retries():
    class Session:
        def get(self, *a, **k):
            return type("R", (), {"status_code": 500, "content": b""})()

    with pytest.raises(RuntimeError, match="after 2 tries"):
        ecb.download("u", {}, timeout=1, retries=2, session=Session(), sleep=lambda s: None)


def test_snapshot_round_trip(cfg, ecb_sample_bytes, tmp_path):
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        db.export_snapshot(conn, cfg.snapshot_dir)
        original = db.read_curve_params(conn)
    with db.connect(tmp_path / "fresh.sqlite") as conn2:
        n = db.load_snapshot(conn2, cfg.snapshot_dir)
        restored = db.read_curve_params(conn2)
    assert n == 10
    pd.testing.assert_frame_equal(original[PARAM_COLS], restored[PARAM_COLS], rtol=0, atol=0)
