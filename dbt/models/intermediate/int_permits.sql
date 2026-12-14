-- One row per permit: both extracts joined, classified, and given a survival-analysis clock.
with sub as (select * from {{ ref('stg_permits_submitted') }}),
     iss as (select * from {{ ref('stg_permits_issued') }}),

joined as (
    select
        coalesce(s.permit_nbr, i.permit_nbr)                         as permit_nbr,
        coalesce(s.submitted_date, i.submitted_date)                 as submitted_date,
        i.issue_date,
        -- the latest status wins, whichever extract saw it
        case when s.status_date is null or i.status_date > s.status_date
             then i.status else s.status end                         as status,
        greatest(s.status_date, i.status_date)                       as status_date,
        coalesce(s.address, i.address)                               as address,
        coalesce(s.zip_code, i.zip_code)                             as zip_code,
        coalesce(s.council_district, i.council_district)             as council_district,
        coalesce(s.apn, i.apn)                                       as apn,
        coalesce(s.community_plan_area, i.community_plan_area)       as community_plan_area,
        coalesce(s.neighborhood_council, i.neighborhood_council)     as neighborhood_council,
        coalesce(s.census_tract, i.census_tract)                     as census_tract,
        coalesce(s.permit_type, i.permit_type)                       as permit_type,
        coalesce(s.permit_sub_type, i.permit_sub_type)               as permit_sub_type,
        coalesce(s.plan_check_track, i.plan_check_track)             as plan_check_track,
        coalesce(s.valuation, i.valuation)                           as valuation,
        coalesce(s.lat, i.lat)                                       as lat,
        coalesce(s.lon, i.lon)                                       as lon,
        coalesce(s.work_desc, i.work_desc)                           as work_desc,
        coalesce(s.is_solar, i.is_solar)                             as is_solar,
        s.permit_nbr is not null                                     as in_submitted_extract,
        i.permit_nbr is not null                                     as in_issued_extract,
        max(greatest(s.refreshed_on, i.refreshed_on)) over ()        as as_of_date
    from sub s
    full outer join iss i on s.permit_nbr = i.permit_nbr
),

classified as (
    select
        *,
        upper(coalesce(work_desc, '')) as wd,
        case
            when status in ('Submitted', 'PC Assigned', 'PC in Progress', 'Plans on Hold', 'No Progress',
                            'Verifications in Progress', 'PC Info Complete', 'Submitted for Quality Review',
                            'Quality Review Completed', 'Reviewed by Supervisor', 'Submitted for Sprvsr Rvw',
                            'Submitted for Second Quality R', 'Hold Released', 'Re-activate Application',
                            'Re-Activate Application')                             then '1 In plan check'
            when status in ('Corrections Issued', 'Re-Submittal Required')         then '2 Corrections requested'
            when status in ('PC Approved', 'Ready to Issue', 'Not Ready to Issue') then '3 Approved, not yet issued'
            when status in ('Issued', 'Re-Activate Permit', 'Permit Extended', 'Not Ready for Inspection',
                            'Order to Comply Issued')                              then '4 Issued (building)'
            when status in ('CofO in Progress', 'OK for CofC', 'OK to Issue CofC', 'TCO Issued',
                            'CofO Reactivated', 'Intent to Correct CofC')          then '5 Final inspection'
            when status in ('Permit Finaled', 'CofO Issued', 'CofC Issued', 'CofO Corrected', 'CofC Corrected',
                            'CofO Superseded')
                                                                                   then '6 Complete'
            when status in ('Permit Expired', 'Permit Closed', 'Refund in Progress', 'Intent to Revoke',
                            'Permit Withdrawn', 'Application Withdrawn', 'Cancelled', 'Permit Revoked',
                            'Refund Denied')                                       then '7 Expired or withdrawn'
            when status is null or status in ('*')                                 then '8 Status unknown'
            else 'Unmapped'
        end as funnel_stage
    from joined
),

flagged as (
    select
        *,
        submitted_date >= date '{{ var("fire_date") }}'
            and regexp_matches(wd, 'WILD ?FIRE|FIRE REBUILD|PALISADES FIRE')      as is_wildfire_rebuild,
        regexp_matches(wd, '\bJ?ADUS?\b|ACCESSORY DWELLING')                      as is_adu,
        -- LADBS numbers revisions of a permit with a non-zero suffix in the middle block (21010-10001-04903)
        right(split_part(permit_nbr, '-', 2), 4) <> '0000'                        as is_supplemental,
        -- Standard Plan program templates are filed at a placeholder address, not at a lot: plans, not homes.
        coalesce(address, '') like '%STANDARD PLAN WAY%'                          as is_standard_plan,
        -- A new house: names a single-family home, is not a revision, and is not an ADU or garage
        -- "accessory to (existing) single-family dwelling" (the accessory term comes first there).
        permit_type = 'Bldg-New'
            and permit_sub_type = '1 or 2 Family Dwelling'
            and right(split_part(permit_nbr, '-', 2), 4) = '0000'
            and not is_standard_plan
            and regexp_matches(wd, 'SINGLE[ -]?FAMILY|\bSFDS?\b|\bSFRS?\b')
            and not regexp_matches(wd, '(\bJ?ADUS?\b|ACCESSORY|EXISTING)[^.]*(SINGLE[ -]?FAMILY|\bSFDS?\b|\bSFRS?\b)')
                                                                                  as is_new_single_family_home,
        date_diff('day', submitted_date, issue_date)                              as days_to_issue
    from classified
)

select
    permit_nbr, submitted_date, issue_date, status, status_date, funnel_stage,
    address, zip_code, council_district, apn, community_plan_area, neighborhood_council, census_tract,
    permit_type, permit_sub_type, plan_check_track, valuation, lat, lon, work_desc, is_solar,
    is_wildfire_rebuild, is_adu, is_supplemental, is_standard_plan, is_new_single_family_home,
    -- Emergency Executive Orders: EO1 = like-for-like rebuild (<=110% of the lost home), EO8 = zoning-compliant
    -- rebuild beyond 110% in the Coastal Zone. "Ineligible" is checked first because it often sits next to "EO1".
    case
        when not is_wildfire_rebuild then null
        when regexp_matches(wd, '\b(IN|NON[ -]?|NOT )ELIGIBLE')  then 'Not EO-eligible'
        when regexp_matches(wd, '\bE\.?O\.? ?-?8\b')             then 'EO8 zoning-compliant'
        when regexp_matches(wd, '\bE\.?O\.? ?-?1\b')             then 'EO1 like-for-like'
        else 'Not stated'
    end as rebuild_track,
    case
        when is_new_single_family_home and is_wildfire_rebuild
            then 'Palisades rebuild (2025+)'
        when is_new_single_family_home and not is_wildfire_rebuild and coalesce(zip_code, '') <> '90272'
             and submitted_date between date '{{ var("prefire_start") }}' and date '{{ var("prefire_end") }}'
            then 'Citywide before the fire (2022-24)'
        when is_new_single_family_home and not is_wildfire_rebuild and coalesce(zip_code, '') <> '90272'
             and submitted_date >= date '{{ var("fire_date") }}'
            then 'Citywide since the fire (2025+)'
    end as comparison_group,
    in_submitted_extract, in_issued_extract, as_of_date,
    issue_date is not null                                       as is_issued,
    days_to_issue,
    -- Survival clock: issued permits stop at issue; withdrawn ones are censored when they left;
    -- everything still in the pipeline is censored at the data's as-of date.
    case
        when issue_date is not null                   then days_to_issue
        when funnel_stage = '7 Expired or withdrawn'  then date_diff('day', submitted_date, status_date)
        else date_diff('day', submitted_date, as_of_date)
    end                                                          as days_observed,
    -- data-quality flags (counted in mart_data_quality)
    days_to_issue < 0                                            as dq_issued_before_submitted,
    issue_date is null and funnel_stage in ('4 Issued (building)', '5 Final inspection', '6 Complete')
                                                                 as dq_issued_status_without_date,
    lat is null                                                  as dq_missing_location,
    submitted_date is null                                       as dq_missing_submitted_date
from flagged
