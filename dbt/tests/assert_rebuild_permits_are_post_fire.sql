-- A "wildfire rebuild" can only be filed after the fire started.
select permit_nbr, submitted_date
from {{ ref('fct_permits') }}
where is_wildfire_rebuild and submitted_date < date '{{ var("fire_date") }}'
