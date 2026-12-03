"""D13: dates whose Svensson parameters miss the ECB's own published spot rates leave the pricing history."""

from __future__ import annotations

from eurorisk import ecb
from eurorisk.quality import check_spot_rates


def test_clean_fixture_passes(ecb_sample_long):
    params = ecb.params_wide(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR'")
    q = check_spot_rates(params, spot, max_error_bp=0.1)
    assert len(q) == 10
    assert q["usable"].all()
    assert (q["n_compared"] == 7).all()
    assert q["max_abs_err_bp"].max() < 1e-4


def test_corrupted_beta0_is_flagged(ecb_sample_long):
    params = ecb.params_wide(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR'")
    bad = (params.date == "2020-03-18") & (params.curve_id == "G_N_A")
    params.loc[bad, "beta0"] -= 0.05  # 5 bp at the long end, like 2022-06-23
    q = check_spot_rates(params, spot, max_error_bp=0.1).set_index(["date", "curve_id"])
    assert not q.loc[("2020-03-18", "G_N_A"), "usable"]
    assert q.loc[("2020-03-18", "G_N_A"), "max_abs_err_bp"] > 1.0
    assert q["usable"].sum() == 9


def test_date_without_published_rates_is_usable(ecb_sample_long):
    params = ecb.params_wide(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR' and date != '2006-06-30'")
    q = check_spot_rates(params, spot, max_error_bp=0.1).set_index(["date", "curve_id"])
    assert q.loc[("2006-06-30", "G_N_A"), "n_compared"] == 0
    assert q.loc[("2006-06-30", "G_N_A"), "usable"]
