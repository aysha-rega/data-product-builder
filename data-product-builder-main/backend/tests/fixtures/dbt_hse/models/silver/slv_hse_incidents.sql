-- Silver: one row per incident, typed and cleaned.
select
    cast(incident_id as integer) as incident_id,
    site_id,
    cast(incident_date as date) as incident_date,
    lower(incident_type) as incident_type,
    cast(is_recordable as boolean) as is_recordable,
    cast(is_lost_time as boolean) as is_lost_time,
    cast(coalesce(days_lost, 0) as integer) as days_lost,
    trim(reported_by) as reported_by
from {{ source('bronze', 'brz_hse_incidents') }}
