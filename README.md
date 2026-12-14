# Palisades Rebuild Permit Tracker

How fast is Los Angeles really issuing permits to rebuild homes lost in the January 2025 Palisades Fire?

In 2025, Mayor Karen Bass's office said Palisades rebuild permits were being approved "nearly three times faster" than typical single-family homes before the fire. This project rebuilds that comparison from the city's own open data. Every week it refreshes about 500,000 permit records, tests them, models the wait with survival analysis, and publishes a dashboard.

**Live dashboard:** https://varunteja-repo.github.io/palisades-rebuild-tracker/ (GitHub Pages, built from `docs/`)

**Sources and methods (PDF):** [`docs/sources.pdf`](docs/sources.pdf), the data sources, selection rules and credits behind the dashboard and the project video.

## What the data says

Data as of 2026-12-05. The weekly run rewrites [`reports/findings.md`](reports/findings.md) with the current numbers.

- **Within six months, 69% of rebuild applications had a permit.** For other new single-family homes it was 19% of those filed in 2022–24 and 18.5% of those filed since the fire. This is the fairest comparison: it uses the same window for every group, and a Kaplan-Meier estimate counts applications still in review as "not yet issued".
- **Counting only issued permits, Mayor Bass's figure holds.** The medians are 102 vs 293 days, or 2.9×, close to "nearly three times faster".
- **Counting every application, the gap reads wider, but treat it as the high end.** Half of rebuild applications had a permit after 122 days; for 2022–24 applications it took 572 days, 4.7× longer (95% bootstrap interval 4.23–5.18). About a third of the 2022–24 applications never got a permit, and many look abandoned rather than waiting (see Limits).
- **The rest of the city did not speed up.** Homes filed since the fire are no faster than before it at six months. A Cox model that controls for project value and review track puts rebuilds at 4.8× the daily permit rate of pre-fire homes and 4.0× that of other homes filed since the fire.
- **The EO1 label is not what makes it fast.** Like-for-like rebuilds under Emergency Executive Order 1 had a hazard ratio of 0.80 (0.68–0.94) against rebuilds not eligible for an order, so they were slightly *slower*. The speed comes from the rebuild program as a whole.
- **Forecast:** of 487 applications still waiting, about 187 (90% interval 170–203) should get permits in the next 90 days. Backtested on 7 past dates, the mean absolute error is 11%, and the actual count landed inside the interval 3 of 7 times. It ran high on all 7, because it assumes waiting applications never withdraw.
- **Data issue found:** 56 "rebuild" applications sit at a placeholder address, `1 STANDARD PLAN WAY`. They are Standard Plan program templates, not homes, and none has been issued. Leaving them in made rebuilds look slower and inflated the forecast. The model now excludes them and reports them as a data-quality check.

## How it works

```mermaid
flowchart LR
  A[data.lacity.org<br/>Socrata API] -->|pipeline/extract.py| B[(Parquet<br/>data/raw)]
  B --> C[dbt staging<br/>type, trim, dedupe]
  C --> D[int_permits<br/>join, classify, survival clock]
  D --> E[marts<br/>27 dbt tests]
  E -->|analysis/survival.py| F[analysis.json<br/>findings.md]
  E -->|pipeline/export.py| G[docs/data/*.json<br/>exports/*.csv]
  F --> H[Dashboard]
  G --> H
  G --> I[Tableau / Power BI]
```

| Layer | Tool | What it does |
|---|---|---|
| Extract | Python, `requests`, DuckDB | Pages through two LADBS datasets (permits submitted `gwh9-jnip`, permits issued `pi9x-tg5x`) with retries, and writes Parquet. |
| Warehouse | DuckDB | Local columnar warehouse; the same SQL runs on Snowflake or BigQuery with small changes. |
| Transform | dbt Core + dbt-duckdb | Staging, intermediate and mart models; a shared column macro; `unique`, `not_null` and `accepted_values` tests plus two custom SQL tests. |
| Statistics | statsmodels, pandas | Kaplan-Meier curves, log-rank tests, Cox proportional-hazards models, bootstrap interval, conditional-survival forecast with a backtest. |
| Dashboard | HTML, SVG, JavaScript | No framework and no chart library; reads the exported JSON. |
| Automation | GitHub Actions | Weekly run: extract → dbt build → analysis → export → commit. |

### Key SQL ideas

- Deduplicate each extract with `qualify row_number() over (partition by permit_nbr order by status_date desc) = 1`.
- A full outer join of the submitted and issued extracts, where the latest status wins.
- Classify new single-family homes, wildfire rebuilds and emergency-order tracks from free text with regular expressions. Exclusions are checked first, for example an ADU "accessory to a single-family dwelling".
- The survival clock: days to issue when issued; censored at withdrawal; otherwise censored at the data's as-of date.
- Running totals and the open pipeline per month with window functions over a `generate_series` calendar.

## Run it

Requires Python 3.12.

```bash
make setup      # virtualenv + pinned dependencies
make all        # extract (~740k rows, a few minutes) -> dbt build -> analysis -> export
make test       # unit tests for the statistics helpers
make serve      # dashboard at http://localhost:8000
```

Run dbt from inside `dbt/`, since its DuckDB path is relative (the Makefile does this). Setting `SOCRATA_APP_TOKEN` is optional; it avoids anonymous API throttling.

## Main table: `fct_permits`

One row per permit application with a submitted date.

| Column | Meaning |
|---|---|
| `permit_nbr` | LADBS permit number (unique, tested) |
| `submitted_date`, `issue_date` | Application and issue dates |
| `funnel_stage` | Status grouped into 8 stages, from "In plan check" to "Expired or withdrawn" (accepted values tested) |
| `is_wildfire_rebuild` | Filed after 2025-01-07 and the description names a wildfire rebuild |
| `is_new_single_family_home` | New house; excludes revisions, ADUs and Standard Plan templates |
| `rebuild_track` | EO1 like-for-like, EO8 zoning-compliant, Not EO-eligible, or Not stated |
| `comparison_group` | Palisades rebuild (2025+), Citywide before the fire (2022-24), or Citywide since the fire (2025+) |
| `days_observed`, `is_issued` | Survival time and event flag |
| `in_analysis` | Passes the data-quality rules used by the statistics |

Marts: `mart_rebuild_monthly`, `mart_rebuild_funnel`, `mart_rebuild_map`, `mart_group_summary`, `mart_data_quality`. CSV copies in `exports/` load straight into Tableau Public or Power BI.

## Data-quality checks

Run on every refresh and shown on the dashboard: duplicate permit numbers in each extract, issue dates before submission, "issued" statuses with no issue date, missing or out-of-range coordinates, missing submitted dates (Express over-the-counter permits, by design), Standard Plan templates, and blank statuses.

## Limits

- The clock runs from submission to issue. That is not exactly "approval", which the city may measure differently.
- Withdrawn applications are censored when they left; they never count as issued. The forecast assumes no waiting application withdraws, so it leans high.
- About 36% of the 2022–24 comparison applications never got a permit, and none of them is marked withdrawn: most have sat in plan check for over two years. Many are probably abandoned files the city never closed. They count as still waiting, which pushes up the full-follow-up median (572 days), the 4.7× ratio and the Cox hazard ratios. The six-month share is the least affected measure.
- Rebuild status and emergency-order tracks come from the free-text work description, so a mislabelled description lands in the wrong group.
- The pre-fire comparison includes every new single-family home citywide, including small-lot and SB 9 projects, which can be more complex than a rebuild.
- The proportional-hazards assumption of the Cox models was not formally tested.

## Sources

- City of Los Angeles open data: [LADBS permits submitted](https://data.lacity.org/d/gwh9-jnip), [LADBS permits issued](https://data.lacity.org/d/pi9x-tg5x)
- [Mayor Bass's office, November 2025: rebuild permits approved "nearly three times faster"](https://web.archive.org/web/20251210120048/https://mayor.lacity.gov/news/mayor-bass-announces-first-approvals-under-new-standard-plan-pilot-program-further-expedite) (archived copy; the original page is no longer on the Mayor's site)
- [Mayor Bass's executive actions to streamline Palisades rebuilding](https://web.archive.org/web/20251210112544/https://mayor.lacity.gov/news/mayor-bass-issues-new-executive-actions-further-streamline-palisades-rebuilding) (archived copy)
- [LA City Planning: Palisades rebuild FAQ](https://planning.lacity.gov/odocument/e36a2c30-8689-46b7-840c-9de3619b4a50/Palisades_Rebuild_FAQs.pdf)
- [Emergency Executive Order 1 implementation guidelines](https://planning.lacity.gov/odocument/a63c5fc2-1a24-4d9c-b86b-04abeb26882d/EO_1_Implementation_Guidelines.pdf)
