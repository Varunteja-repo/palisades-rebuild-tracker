-- Analysis-ready permit fact table. in_analysis marks rows clean enough for time-to-issue statistics.
select
    *,
    submitted_date >= date '2020-01-01'
        and not coalesce(dq_issued_before_submitted, false)
        and not dq_issued_status_without_date
        and days_observed >= 0                                  as in_analysis
from {{ ref('int_permits') }}
where submitted_date is not null
