-- Data-quality scorecard: one row per check, with how many permits fail it.
with p as (select * from {{ ref('int_permits') }}),
raw_counts as (
    select 'Duplicate permit numbers in the submitted extract' as check_name,
           (select count(*) - count(distinct trim(permit_nbr)) from {{ source('ladbs', 'submitted') }}) as failing,
           (select count(*) from {{ source('ladbs', 'submitted') }}) as total
    union all
    select 'Duplicate permit numbers in the issued extract',
           (select count(*) - count(distinct trim(permit_nbr)) from {{ source('ladbs', 'issued') }}),
           (select count(*) from {{ source('ladbs', 'issued') }})
),
flag_counts as (
    select 'Issue date before submitted date'        as check_name, count(*) filter (where dq_issued_before_submitted)    as failing, count(*) as total from p
    union all
    select 'Issued status but no issue date',                       count(*) filter (where dq_issued_status_without_date),  count(*) from p
    union all
    select 'Missing or invalid map location',                       count(*) filter (where dq_missing_location),            count(*) from p
    union all
    select 'No submitted date (Express over-the-counter permits, by design)', count(*) filter (where dq_missing_submitted_date),      count(*) from p
    union all
    select 'Standard Plan templates at a placeholder address (excluded from home counts)', count(*) filter (where is_standard_plan), count(*) from p
    union all
    select 'Status blank or unreadable',                            count(*) filter (where funnel_stage = '8 Status unknown'), count(*) from p
)
select check_name, failing, total, round(100.0 * failing / nullif(total, 0), 2) as pct_failing
from (select * from raw_counts union all select * from flag_counts)
