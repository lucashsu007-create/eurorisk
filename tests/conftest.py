from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from eurorisk import dates as dt
from eurorisk.config import load_config

FIXTURES = Path(__file__).parent / "fixtures"
ECB_SAMPLE = FIXTURES / "ecb_sample.csv"
"""Raw ECB SDMX CSV (detail=dataonly) for 5 dates x 2 curves x 17 series, downloaded 2026-12-03 from
https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A+G_N_C.SV_C_YM.{BETA0..TAU2,
SR_3M,SR_1Y,SR_2Y,SR_5Y,SR_10Y,SR_20Y,SR_30Y,PY_2Y,PY_5Y,PY_10Y,PY_30Y}?startPeriod=D&endPeriod=D
for D in 2006-06-30, 2008-10-15, 2012-07-26, 2020-03-18, 2026-12-02."""


@pytest.fixture
def cfg(tmp_path):
    base = load_config()
    return dataclasses.replace(
        base,
        raw_dir=tmp_path / "raw",
        snapshot_dir=tmp_path / "snapshot",
        db=tmp_path / "test.sqlite",
    )


@pytest.fixture(scope="session")
def ecb_sample_bytes() -> bytes:
    return ECB_SAMPLE.read_bytes()


@pytest.fixture(scope="session")
def ecb_sample_long() -> pd.DataFrame:
    from eurorisk.ecb import parse_csv

    return parse_csv(ECB_SAMPLE.read_bytes())


def synthetic_params(n_days: int, seed: int) -> pd.DataFrame:
    """Random-walk Svensson betas on TARGET days (taus fixed), seeded from the config seed."""
    days, d = [], date(2019, 1, 2)
    while len(days) < n_days:
        if dt.is_business_day(d):
            days.append(d)
        d += timedelta(days=1)
    rng = np.random.default_rng(seed)
    base = np.array([2.0, -1.0, 1.0, 1.5])
    betas = base + np.cumsum(rng.normal(0.0, 0.03, size=(n_days, 4)), axis=0)
    return pd.DataFrame({
        "date": [x.isoformat() for x in days], "curve_id": "G_N_A",
        "beta0": betas[:, 0], "beta1": betas[:, 1], "beta2": betas[:, 2], "beta3": betas[:, 3],
        "tau1": 1.5, "tau2": 10.0,
    })
