"""Data layer: parse ECB CSV, store raw files with checksums, idempotent update, snapshot round trip."""

from __future__ import annotations

from datetime import date
from urllib.parse import unquote

import pandas as pd
import pytest

from eurorisk import db, ecb

PARAM_COLS = ["beta0", "beta1", "beta2", "beta3", "tau1", "tau2"]


def _fake_fetch_from(sample: bytes, extra_rows: list[str] | None = None):
    """A fake ECB: serves the fixture rows whose DATA_TYPE_FM is in the requested key and whose
    TIME_PERIOD is on or after startPeriod, as the real API does."""
    header, *rows = sample.decode().splitlines()
    rows = rows + (extra_rows or [])
    calls = []

    def fetch(url: str, params: dict) -> bytes:
        calls.append((url, dict(params)))
        key = unquote(url.rsplit("/", 1)[1])
        types = set(key.split(".")[-1].split("+"))
        start = params.get("startPeriod", "0000-00-00")
        keep = [r for r in rows if r.split(",")[7] in types and r.split(",")[8] >= start]
        return ("\n".join([header, *keep]) + "\n").encode()

    fetch.calls = calls
    fetch.rows = rows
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
    """A repeated update (same day or later, no new ECB data) changes nothing: no new values, no new
    raw files, no new raw_downloads rows - although its overlap query returns different bytes."""
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        first = ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        counts1 = db.table_counts(conn)
        params1 = db.read_curve_params(conn)
        files1 = sorted(p.name for p in cfg.raw_dir.rglob("*.csv"))
        second = ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        third = ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 4))
        counts3 = db.table_counts(conn)
        params3 = db.read_curve_params(conn)
        files3 = sorted(p.name for p in cfg.raw_dir.rglob("*.csv"))

    assert counts1["curve_params"] == 10
    assert counts1["ecb_rates"] == 5 * 2 * (6 + 4)  # config asks SR 1Y..30Y (no 3M) and 4 PY
    assert counts1["raw_downloads"] == 3
    assert set(first.values()) == {"stored"}
    assert set(second.values()) == set(third.values()) == {"unchanged"}
    assert counts3 == counts1 and files3 == files1
    pd.testing.assert_frame_equal(params1, params3)


def test_new_ecb_day_is_stored_with_its_raw_file(cfg, ecb_sample_bytes):
    fetch = _fake_fetch_from(ecb_sample_bytes)
    with db.connect(cfg.db) as conn:
        ecb.update(cfg, conn, fetch=fetch, today=date(2026, 12, 3))
        # the ECB publishes 2026-12-03: copy the 2026-12-02 rows with a new date and a small change
        new = [r.replace("2026-12-02", "2026-12-03") for r in fetch.rows if ",2026-12-02," in r]
        new = [",".join(r.split(",")[:9] + [str(float(r.split(",")[9]) + 0.001)]) for r in new]
        fetch2 = _fake_fetch_from(ecb_sample_bytes, extra_rows=new)
        status = ecb.update(cfg, conn, fetch=fetch2, today=date(2026, 12, 4))
        counts = db.table_counts(conn)
    assert set(status.values()) == {"stored"}
    assert counts["curve_params"] == 12 and counts["raw_downloads"] == 6
    assert {p.parent.name for p in cfg.raw_dir.rglob("*.csv")} == {"2026-12-03", "2026-12-04"}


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


def test_download_404_is_an_error():
    """The ECB answers 404 'No Series was returned' for a mistyped key. With the 10-day overlap a
    correct key always returns data, so 404 must fail loudly, not read as 'no new data'."""
    class Session:
        def get(self, *a, **k):
            return type("R", (), {"status_code": 404, "content": b'{"detail":"No Series was returned"}'})()

    with pytest.raises(RuntimeError, match="404"):
        ecb.download("u", {}, timeout=1, retries=3, session=Session(), sleep=lambda s: None)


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


def test_config_rejects_conventions_that_are_not_implemented(tmp_path):
    from eurorisk.config import DEFAULT_CONFIG, load_config

    text = DEFAULT_CONFIG.read_text().replace('calendar = "TARGET"', 'calendar = "NYSE"')
    bad = tmp_path / "config.toml"
    bad.write_text(text)
    with pytest.raises(ValueError, match="calendar"):
        load_config(bad)
