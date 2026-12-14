-- One row per permit application submitted since 2020.
-- The extract can repeat a permit number; keep the row with the latest status.
select {{ permit_columns() }}
from {{ source('ladbs', 'submitted') }}
where nullif(trim(permit_nbr), '') is not null
qualify row_number() over (
    partition by trim(permit_nbr)
    order by try_cast(status_date as timestamp) desc nulls last
) = 1
