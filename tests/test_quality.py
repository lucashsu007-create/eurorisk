"""D13: dates whose Svensson parameters miss the ECB's own published spot rates leave the pricing history."""

from __future__ import annotations

import pandas as pd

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


def test_snapshot_exclusions_cover_dates_that_cannot_be_checked(ecb_sample_long):
    """Offline (no published spot rates stored) the check cannot see a bad day; the exclusion list
    committed with the snapshot must still drop it (review finding, D13)."""
    from eurorisk.quality import apply_exclusions, exclusions_to_keep

    params = ecb.params_wide(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR'")
    bad = (params.date == "2020-03-18") & (params.curve_id == "G_N_A")
    params.loc[bad, "beta0"] -= 0.05
    online = check_spot_rates(params, spot, max_error_bp=0.1)
    kept = exclusions_to_keep(online, inherited=None)
    assert kept[["date", "curve_id"]].values.tolist() == [["2020-03-18", "G_N_A"]]

    offline = check_spot_rates(params, spot.iloc[0:0], max_error_bp=0.1)  # nothing to compare
    assert offline["usable"].all()
    fixed = apply_exclusions(offline, kept).set_index(["date", "curve_id"])
    assert not fixed.loc[("2020-03-18", "G_N_A"), "usable"]
    assert fixed["usable"].sum() == 9
    # the list survives an offline rebuild unchanged
    pd.testing.assert_frame_equal(exclusions_to_keep(apply_exclusions(offline, kept), inherited=kept), kept)


def test_a_checked_date_overrides_the_inherited_list(ecb_sample_long):
    """If published rates now show a date is fine (e.g. the ECB corrected it), the check wins."""
    from eurorisk.quality import apply_exclusions

    params = ecb.params_wide(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR'")
    inherited = pd.DataFrame({"date": ["2020-03-18"], "curve_id": ["G_N_A"], "max_abs_err_bp": [5.0]})
    q = apply_exclusions(check_spot_rates(params, spot, max_error_bp=0.1), inherited)
    assert q["usable"].all()
