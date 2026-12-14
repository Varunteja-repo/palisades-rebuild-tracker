-- One point per rebuild home application for the dashboard map.
-- Street addresses are left out on purpose: these are fire survivors' homes.
select
    permit_nbr,
    round(lat, 5) as lat,
    round(lon, 5) as lon,
    funnel_stage,
    rebuild_track,
    submitted_date,
    issue_date,
    days_observed,
    is_issued,
    valuation
from {{ ref('fct_permits') }}
where comparison_group = 'Palisades rebuild (2025+)' and lat is not null
