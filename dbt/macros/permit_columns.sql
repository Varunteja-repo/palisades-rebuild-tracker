{# Typed, trimmed columns shared by both LADBS extracts. Raw values are text; try_cast turns junk into NULL instead of failing. #}
{% macro permit_columns() %}
    trim(permit_nbr)                                        as permit_nbr,
    nullif(trim(primary_address), '')                       as address,
    nullif(left(trim(zip_code), 5), '')                     as zip_code,
    try_cast(cd as integer)                                 as council_district,
    nullif(trim(apn), '')                                   as apn,
    nullif(trim(zone), '')                                  as zoning,
    nullif(trim(apc), '')                                   as area_planning_commission,
    nullif(trim(cpa), '')                                   as community_plan_area,
    nullif(trim(cnc), '')                                   as neighborhood_council,
    nullif(trim(ct), '')                                    as census_tract,
    permit_group,
    permit_type,
    permit_sub_type,
    try_cast(submitted_date as timestamp)::date             as submitted_date,
    trim(status_desc)                                       as status,
    try_cast(status_date as timestamp)::date                as status_date,
    try_cast(valuation as double)                           as valuation,
    -- (0,0) and points far outside the city are geocoding failures, not locations
    case when try_cast(lat as double) between 33.6 and 34.9
          and try_cast(lon as double) between -119.0 and -117.6
         then try_cast(lat as double) end                   as lat,
    case when try_cast(lat as double) between 33.6 and 34.9
          and try_cast(lon as double) between -119.0 and -117.6
         then try_cast(lon as double) end                   as lon,
    nullif(trim(work_desc), '')                             as work_desc,
    ev = 'Y'                                                as is_ev_charger,
    solar = 'Y'                                             as is_solar,
    business_unit                                           as plan_check_track,
    try_cast(refresh_time as timestamp)::date               as refreshed_on
{% endmacro %}
