"""Checks for the survival helpers on data with a known answer."""
import numpy as np
import pandas as pd

from analysis.survival import as_seen_on, backtest, forecast, km, km_median, surv_at


def test_km_without_censoring_is_the_empirical_survival():
    sf = km([10, 20, 30, 40], [1, 1, 1, 1])
    assert np.allclose(surv_at(sf, [0, 10, 25, 40, 99]), [1.0, 0.75, 0.5, 0.0, 0.0])
    assert km_median(sf) == 30


def test_censored_applications_do_not_count_as_issued():
    sf = km([10, 20, 30, 40], [1, 0, 0, 0])  # three still waiting
    assert surv_at(sf, 40) == 0.75
    assert km_median(sf) is None  # fewer than half issued, so no median yet


def test_forecast_uses_conditional_probability():
    sf = km([10, 20, 30, 40], [1, 1, 1, 1])
    # waited 15 days (S=0.75); by day 35, S=0.25, so P(issue in next 20 days) = 1 - 0.25/0.75 = 2/3
    f = forecast([15, 15, 15], sf, 20)
    assert f["expected"] == 2.0
    assert f["low"] <= 2.0 <= f["high"]


def test_backtest_hides_the_future():
    d = pd.DataFrame({
        "submitted_date": pd.to_datetime(["2025-01-01", "2025-01-01", "2025-03-01"]),
        "issue_date": pd.to_datetime(["2025-01-21", "2025-02-20", None]),
        "status_date": pd.to_datetime(["2025-01-21", "2025-02-20", "2025-03-05"]),
        "funnel_stage": ["4 Issued (building)", "4 Issued (building)", "1 In plan check"],
        "is_issued": [True, True, False],
    })
    seen = as_seen_on(d, pd.Timestamp("2025-02-01"))
    assert len(seen) == 2                      # the March application did not exist yet
    assert seen.e.tolist() == [1, 0]           # the Feb 20 permit was still pending on Feb 1
    assert seen.t.tolist() == [20, 31]
    assert seen.pending.tolist() == [False, True]


def test_backtest_counts_only_applications_filed_before_the_cutoff():
    cutoff = pd.Timestamp("2025-06-01")
    # 60 issued long before the cutoff (enough history to run), one waiting at the cutoff and issued
    # on Jun 11, and one filed after the cutoff and issued on Jun 20, which the forecast could not know.
    sub = pd.to_datetime(["2025-01-01"] * 60 + ["2025-05-01", "2025-06-05"])
    iss = pd.to_datetime(["2025-02-01"] * 60 + ["2025-06-11", "2025-06-20"])
    d = pd.DataFrame({"submitted_date": sub, "issue_date": iss, "status_date": iss,
                      "funnel_stage": ["4 Issued (building)"] * 62, "is_issued": [True] * 62})
    first = backtest(d, cutoff + pd.Timedelta(days=90), horizon=90)[0]
    assert first["cutoff"] == "2025-06-01"
    assert first["actual"] == 1
