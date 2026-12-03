"""Smoke test: the Streamlit dashboard runs on a small database without errors."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from eurorisk import db, pipeline

from .conftest import synthetic_params

APP = Path(__file__).resolve().parents[1] / "app" / "dashboard.py"


@pytest.fixture(scope="module")
def small_db(tmp_path_factory):
    from eurorisk.config import load_config

    tmp = tmp_path_factory.mktemp("dash")
    cfg = dataclasses.replace(load_config(), db=tmp / "dash.sqlite", raw_dir=tmp / "raw",
                              snapshot_dir=tmp / "snap", window=40, sensitivity_windows=(20, 60))
    with db.connect(cfg.db) as conn:
        db.upsert_curve_params(conn, synthetic_params(160, cfg.seed), source="snapshot", download_id=None)
    pipeline.cmd_build(cfg)
    return cfg.db


def test_dashboard_renders(small_db, monkeypatch):
    monkeypatch.setenv("EURORISK_DB", str(small_db))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [m.label for m in at.metric]
    assert labels[:4] == ["Portfolio value", "DV01 (€ per bp)", "1-day 99% VaR", "Next-day P&L"]
    assert len(at.dataframe) >= 2  # positions and backtest tables


def test_dashboard_changes_date_and_window(small_db, monkeypatch):
    monkeypatch.setenv("EURORISK_DB", str(small_db))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    first_value = at.metric[0].value
    at.date_input(key="day").set_value(at.date_input(key="day").min).run()
    assert not at.exception
    assert at.metric[0].value != first_value
    at.radio(key="window").set_value(20).run()
    assert not at.exception
