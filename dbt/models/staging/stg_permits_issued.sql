-- One row per permit issued since 2020 (some were submitted before 2020).
select
    {{ permit_columns() }},
    use_desc,
    try_cast(issue_date as timestamp)::date as issue_date
from {{ source('ladbs', 'issued') }}
where nullif(trim(permit_nbr), '') is not null
qualify row_number() over (
    partition by trim(permit_nbr)
    order by try_cast(status_date as timestamp) desc nulls last
) = 1
