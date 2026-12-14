-- Plain descriptive stats per comparison group (issued permits only, so biased fast;
-- the survival analysis in analysis/survival.py corrects for applications still waiting).
select
    comparison_group,
    count(*)                                                     as applications,
    count(*) filter (where is_issued)                            as issued,
    round(100.0 * count(*) filter (where is_issued) / count(*), 1) as pct_issued,
    quantile_cont(days_to_issue, 0.25) filter (where is_issued)  as p25_days_issued_only,
    median(days_to_issue) filter (where is_issued)               as median_days_issued_only,
    quantile_cont(days_to_issue, 0.75) filter (where is_issued)  as p75_days_issued_only,
    median(valuation)                                            as median_valuation
from {{ ref('fct_permits') }}
where comparison_group is not null and in_analysis
group by all
order by comparison_group
