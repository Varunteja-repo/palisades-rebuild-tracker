-- Where every Palisades rebuild home application sits today, by emergency-order track.
select
    funnel_stage,
    rebuild_track,
    count(*)                                                     as permits,
    round(100.0 * count(*) / sum(count(*)) over (partition by rebuild_track), 1) as pct_of_track
from {{ ref('fct_permits') }}
where comparison_group = 'Palisades rebuild (2025+)'
group by funnel_stage, rebuild_track
order by rebuild_track, funnel_stage
