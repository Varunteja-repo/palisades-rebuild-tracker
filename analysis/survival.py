"""Time-to-permit statistics for the Palisades rebuild, written for the dashboard and the findings report.

Why survival analysis: thousands of rebuild applications are still waiting. Averaging only the issued ones
would make the rebuild look faster than it is. Kaplan-Meier counts a waiting application as "not issued yet"
for as long as we have watched it (right-censoring), so the curves and medians stay honest.

Outputs: docs/data/analysis.json and reports/findings.md
"""
import json
import pathlib
import sys

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse.duckdb"
REBUILD, PREFIRE, POSTFIRE = (
    "Palisades rebuild (2025+)",
    "Citywide before the fire (2022-24)",
    "Citywide since the fire (2025+)",
)
CURVE_DAYS = np.arange(0, 721, 7)
RNG = np.random.default_rng(7)


def km(time, event):
    return sm.SurvfuncRight(np.asarray(time, float), np.asarray(event, int))


def surv_at(sf, t):
    """Kaplan-Meier survival S(t) at arbitrary times (a right-continuous step function)."""
    idx = np.searchsorted(sf.surv_times, np.asarray(t, float), side="right") - 1
    return np.where(idx < 0, 1.0, sf.surv_prob[np.clip(idx, 0, None)])


def km_median(sf):
    """First time S(t) <= 0.5; None if fewer than half have been issued yet."""
    below = np.nonzero(sf.surv_prob <= 0.5)[0]
    return float(sf.surv_times[below[0]]) if below.size else None


def bootstrap_ratio(a: pd.DataFrame, b: pd.DataFrame, n=300):
    """95% interval for median(b) / median(a) by resampling both groups."""
    ratios = []
    for _ in range(n):
        ra = a.sample(len(a), replace=True, random_state=RNG.integers(1 << 31))
        rb = b.sample(len(b), replace=True, random_state=RNG.integers(1 << 31))
        ma = km_median(km(ra.days_observed, ra.is_issued))
        mb = km_median(km(rb.days_observed, rb.is_issued))
        if ma and mb:
            ratios.append(mb / ma)
    return [float(np.percentile(ratios, 2.5)), float(np.percentile(ratios, 97.5))]


def describe(name, d):
    sf = km(d.days_observed, d.is_issued)
    return {
        "name": name,
        "applications": int(len(d)),
        "issued": int(d.is_issued.sum()),
        "median_days": km_median(sf),
        "median_days_issued_only": float(d[d.is_issued].days_observed.median()) if d.is_issued.any() else None,
        "pct_issued_90d": round(100 * (1 - float(surv_at(sf, 90))), 1),
        "pct_issued_180d": round(100 * (1 - float(surv_at(sf, 180))), 1),
        "curve": [[int(t), round(100 * (1 - float(s)), 2)] for t, s in zip(CURVE_DAYS, surv_at(sf, CURVE_DAYS))],
    }


def forecast(pending_age_days, sf, horizon):
    """Expected issues in the next `horizon` days among waiting applications of known age.

    Each application issues with probability 1 - S(age + h) / S(age) (conditional survival).
    The count of issues is Poisson-binomial; a normal approximation gives the 90% interval.
    """
    a = np.asarray(pending_age_days, float)
    s_now = surv_at(sf, a)
    p = np.where(s_now > 0, 1 - surv_at(sf, a + horizon) / np.where(s_now > 0, s_now, 1), 0.0)
    mean, sd = p.sum(), np.sqrt((p * (1 - p)).sum())
    return {"expected": round(float(mean), 1), "low": round(float(max(mean - 1.645 * sd, 0)), 1),
            "high": round(float(mean + 1.645 * sd), 1)}


def as_seen_on(d: pd.DataFrame, cutoff: pd.Timestamp):
    """Rebuild the pipeline as it looked on `cutoff`, using only what was known then."""
    d = d[d.submitted_date < cutoff].copy()
    issued_by = d.issue_date.notna() & (d.issue_date < cutoff)
    left_by = ~d.is_issued & (d.funnel_stage == "7 Expired or withdrawn") & (d.status_date < cutoff)
    end = np.where(issued_by, d.issue_date, np.where(left_by, d.status_date, cutoff))
    d["t"] = (pd.to_datetime(end) - d.submitted_date).dt.days
    d["e"] = issued_by.astype(int)
    d["pending"] = ~issued_by & ~left_by
    return d


def backtest(d: pd.DataFrame, as_of: pd.Timestamp, horizon=90):
    rows = []
    for back in range(horizon, horizon + 181, 30):
        cutoff = as_of - pd.Timedelta(days=back)
        seen = as_seen_on(d, cutoff)
        if seen.e.sum() < 50:
            continue
        f = forecast(seen.t[seen.pending], km(seen.t, seen.e), horizon)
        # only applications already filed at the cutoff: the forecast knows nothing about later filings
        actual = int(((d.submitted_date < cutoff) & (d.issue_date >= cutoff)
                      & (d.issue_date < cutoff + pd.Timedelta(days=horizon))).sum())
        rows.append({"cutoff": cutoff.date().isoformat(), "predicted": f["expected"], "low": f["low"],
                     "high": f["high"], "actual": actual})
    return rows


def cox(df, formula):
    res = smf.phreg(formula, df, status=df.is_issued.astype(int).values, ties="efron").fit()
    ci = np.exp(res.conf_int())
    return [{"term": t, "hazard_ratio": round(float(np.exp(b)), 3), "ci_low": round(float(ci[i][0]), 3),
             "ci_high": round(float(ci[i][1]), 3), "p_value": float(res.pvalues[i])}
            for i, (t, b) in enumerate(zip(res.model.exog_names, res.params))]


def main() -> int:
    con = duckdb.connect(str(DB), read_only=True)
    df = con.sql("""
        select permit_nbr, comparison_group, rebuild_track, days_observed, is_issued, valuation,
               plan_check_track, submitted_date, issue_date, status_date, funnel_stage, as_of_date
        from main.fct_permits
        where in_analysis and comparison_group is not null
        order by permit_nbr  -- fixed row order keeps the seeded bootstrap reproducible
    """).df()
    for c in ("submitted_date", "issue_date", "status_date", "as_of_date"):
        df[c] = pd.to_datetime(df[c])
    df["is_issued"] = df.is_issued.astype(bool)
    as_of = df.as_of_date.max()
    groups = {g: df[df.comparison_group == g] for g in (REBUILD, PREFIRE, POSTFIRE)}
    reb, pre, post = groups[REBUILD], groups[PREFIRE], groups[POSTFIRE]

    out = {"as_of_date": as_of.date().isoformat(), "groups": [describe(g, d) for g, d in groups.items()]}
    med = {g["name"]: g["median_days"] for g in out["groups"]}

    # Ratio of Kaplan-Meier medians. Old applications that were never closed stay "at risk", so this is the high end;
    # the 180-day share in describe() is the fairer headline.
    lr = sm.duration.survdiff(pd.concat([reb, pre]).days_observed, pd.concat([reb, pre]).is_issued.astype(int),
                              np.r_[np.ones(len(reb)), np.zeros(len(pre))])
    out["headline"] = {
        "rebuild_median_days": med[REBUILD],
        "prefire_median_days": med[PREFIRE],
        "postfire_citywide_median_days": med[POSTFIRE],
        "speedup_vs_prefire": round(med[PREFIRE] / med[REBUILD], 2) if med[REBUILD] and med[PREFIRE] else None,
        "speedup_vs_prefire_ci95": bootstrap_ratio(reb, pre),
        "speedup_vs_postfire_citywide": round(med[POSTFIRE] / med[REBUILD], 2) if med[REBUILD] and med[POSTFIRE] else None,
        "logrank_chi2": round(float(lr[0]), 1),
        "logrank_p": float(lr[1]),
    }

    # Like-for-like comparison: same kind of project, controlling for size and review track.
    # Against pre-fire homes it answers "faster than before?"; against other homes filed since the fire it
    # answers "faster than the rest of the city right now?" (rules out a citywide speed-up).
    for label, other in (("prefire", pre), ("postfire", post)):
        both = pd.concat([reb, other]).assign(rebuild=lambda x: (x.comparison_group == REBUILD).astype(int))
        both = both[both.valuation > 0]
        out[f"cox_rebuild_vs_{label}"] = cox(
            both, "days_observed ~ rebuild + np.log(valuation) + C(plan_check_track)")

    # Inside the rebuild: does the EO1 like-for-like fast track move faster than other rebuilds?
    tracks = reb[reb.rebuild_track.isin(["EO1 like-for-like", "Not EO-eligible", "EO8 zoning-compliant"])]
    tracks = tracks.groupby("rebuild_track").filter(lambda g: len(g) >= 30)
    out["tracks"] = [describe(t, d) for t, d in tracks.groupby("rebuild_track")]
    lr_t = sm.duration.survdiff(tracks.days_observed, tracks.is_issued.astype(int), tracks.rebuild_track)
    out["tracks_logrank_p"] = float(lr_t[1])
    tr = tracks[tracks.valuation > 0].assign(
        months_since_fire=lambda x: (x.submitted_date - pd.Timestamp("2025-01-07")).dt.days / 30.44)
    out["cox_tracks"] = cox(
        tr, "days_observed ~ C(rebuild_track, Treatment('Not EO-eligible')) + np.log(valuation) + months_since_fire")

    # Forecast: permits likely to be issued from today's waiting list, plus an honest backtest.
    waiting = reb[~reb.is_issued & (reb.funnel_stage != "7 Expired or withdrawn")]
    sf_reb = km(reb.days_observed, reb.is_issued)
    out["forecast"] = {
        "waiting_applications": int(len(waiting)),
        "horizons": [{"days": h, **forecast(waiting.days_observed, sf_reb, h)} for h in (30, 90, 180)],
        "backtest_90d": backtest(reb, as_of),
    }
    bt = out["forecast"]["backtest_90d"]
    out["forecast"]["backtest_mape_pct"] = (
        round(100 * float(np.mean([abs(r["predicted"] - r["actual"]) / r["actual"] for r in bt if r["actual"]])), 1)
        if bt else None)
    out["forecast"]["backtest_coverage"] = f'{sum(r["low"] <= r["actual"] <= r["high"] for r in bt)}/{len(bt)}'

    (ROOT / "docs" / "data").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "data" / "analysis.json").write_text(json.dumps(out, indent=1))
    write_findings(out)
    print(json.dumps({k: out[k] for k in ("as_of_date", "headline")}, indent=1))
    print("tracks:", [(t["name"], t["applications"], t["median_days"]) for t in out["tracks"]])
    print("forecast:", out["forecast"]["horizons"], "MAPE", out["forecast"]["backtest_mape_pct"],
          "coverage", out["forecast"]["backtest_coverage"])
    return 0


def write_findings(o):
    h, f = o["headline"], o["forecast"]
    reb_hr = next(r for r in o["cox_rebuild_vs_prefire"] if r["term"] == "rebuild")
    post_hr = next(r for r in o["cox_rebuild_vs_postfire"] if r["term"] == "rebuild")
    g180 = {g["name"]: g["pct_issued_180d"] for g in o["groups"]}
    gi = {g["name"]: g["median_days_issued_only"] for g in o["groups"]}
    pre_g = next(g for g in o["groups"] if g["name"] == PREFIRE)
    never_pre = 100 * (1 - pre_g["issued"] / pre_g["applications"])
    eo1 = next((r for r in o["cox_tracks"] if "EO1" in r["term"]), None)
    lines = [
        f"# Findings (data as of {o['as_of_date']})", "",
        "Generated by `analysis/survival.py` on every pipeline run. Times run from application to permit issue.", "",
        "| Group | Applications | Issued | Median days to permit (Kaplan-Meier) | Issued within 90 days | Within 180 days |",
        "|---|---:|---:|---:|---:|---:|",
        *[f"| {g['name']} | {g['applications']:,} | {g['issued']:,} | {g['median_days']:.0f} | {g['pct_issued_90d']}% | {g['pct_issued_180d']}% |"
          if g["median_days"] is not None else
          f"| {g['name']} | {g['applications']:,} | {g['issued']:,} | not reached yet | {g['pct_issued_90d']}% | {g['pct_issued_180d']}% |"
          for g in o["groups"]], "",
        f"- **Within 180 days:** {g180[REBUILD]}% of rebuild applications had a permit, against {g180[PREFIRE]}% of homes "
        f"filed before the fire and {g180[POSTFIRE]}% of other homes filed since. Same window for every group, so this is "
        f"the fairest comparison.",
        f"- **Issued permits only:** median {gi[REBUILD]:.0f} vs {gi[PREFIRE]:.0f} days, "
        f"{gi[PREFIRE] / gi[REBUILD]:.1f}x faster.",
        f"- **Until half of all applications had a permit (Kaplan-Meier median):** {h['rebuild_median_days']:.0f} vs "
        f"{h['prefire_median_days']:.0f} days, {h['speedup_vs_prefire']}x "
        f"(95% bootstrap interval {h['speedup_vs_prefire_ci95'][0]:.2f}x to {h['speedup_vs_prefire_ci95'][1]:.2f}x; "
        f"log-rank {'p < 0.0001' if h['logrank_p'] < 1e-4 else f'p = {h["logrank_p"]:.4f}'}). "
        f"Treat this as the high end: {never_pre:.0f}% of pre-fire applications never got a permit, and old "
        f"applications that were never closed count as still waiting.",
        f"- **Adjusted for project value and review track (Cox model):** on any given day of the wait, a rebuild "
        f"application is {reb_hr['hazard_ratio']:.2f}x as likely to get its permit as a comparable pre-fire application "
        f"(95% CI {reb_hr['ci_low']:.2f} to {reb_hr['ci_high']:.2f}), and {post_hr['hazard_ratio']:.2f}x as likely as other LA "
        f"homes filed since the fire (95% CI {post_hr['ci_low']:.2f} to {post_hr['ci_high']:.2f}). Never-closed old "
        f"applications push these ratios up too.",
    ]
    if eo1:
        faster = "faster" if eo1["hazard_ratio"] > 1 else "slower"
        sig = eo1["ci_low"] > 1 or eo1["ci_high"] < 1
        lines.append(f"- **EO1 like-for-like vs rebuilds not eligible for an emergency order:** hazard ratio "
                     f"{eo1['hazard_ratio']:.2f} (95% CI {eo1['ci_low']:.2f} to {eo1['ci_high']:.2f}), controlling for value "
                     f"and filing month: EO1-tagged applications were {'' if sig else 'not clearly '}{faster}. "
                     f"The speed comes from the rebuild program as a whole, not from the EO1 label."
                     if not (sig and faster == "faster") else
                     f"- **EO1 like-for-like vs rebuilds not eligible:** hazard ratio {eo1['hazard_ratio']:.2f} "
                     f"(95% CI {eo1['ci_low']:.2f} to {eo1['ci_high']:.2f}): the like-for-like track is faster.")
    hz = {x["days"]: x for x in f["horizons"]}
    lines += [
        f"- **Forecast:** of {f['waiting_applications']:,} rebuild applications still waiting, about "
        f"{hz[90]['expected']:.0f} (90% interval {hz[90]['low']:.0f} to {hz[90]['high']:.0f}) should get permits in "
        f"the next 90 days. Backtested on {len(f['backtest_90d'])} past cutoffs: mean absolute error "
        f"{f['backtest_mape_pct']}%, actual inside the interval {f['backtest_coverage']} times. "
        f"The model assumes no waiting application withdraws, so it leans high.",
    ]
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "findings.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
