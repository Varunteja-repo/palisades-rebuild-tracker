-- Month-by-month flow of Palisades rebuild home permits: applications in, permits out, and the open pipeline.
with r as (
    select * from {{ ref('fct_permits') }}
    where comparison_group = 'Palisades rebuild (2025+)' and in_analysis
),
months as (
    select unnest(generate_series(
        date_trunc('month', date '{{ var("fire_date") }}'),
        (select date_trunc('month', max(as_of_date)) from r),
        interval 1 month))::date as month
),
submitted as (select date_trunc('month', submitted_date)::date as month, count(*) as n from r group by 1),
issued as (
    select date_trunc('month', issue_date)::date as month, count(*) as n,
           median(days_to_issue) as median_days
    from r where is_issued group by 1
),
withdrawn as (
    select date_trunc('month', status_date)::date as month, count(*) as n
    from r where not is_issued and funnel_stage = '7 Expired or withdrawn' group by 1
)
select
    m.month,
    coalesce(s.n, 0)                                                    as applications_submitted,
    coalesce(i.n, 0)                                                    as permits_issued,
    i.median_days                                                       as median_days_to_issue,
    sum(coalesce(s.n, 0)) over w                                        as cumulative_submitted,
    sum(coalesce(i.n, 0)) over w                                        as cumulative_issued,
    sum(coalesce(s.n, 0) - coalesce(i.n, 0) - coalesce(x.n, 0)) over w  as open_pipeline
from months m
left join submitted s using (month)
left join issued i using (month)
left join withdrawn x using (month)
window w as (order by m.month)
order by m.month
