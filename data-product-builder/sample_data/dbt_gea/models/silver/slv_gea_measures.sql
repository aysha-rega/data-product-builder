-- Silver: one row per corrective or preventive action.
select
    cast(measure_id as integer) as measure_id,
    serial_number,
    trim(need_for_action) as action_text,
    case cast(priority_id as integer) when 1 then 'high' when 2 then 'medium' else 'low' end as priority,
    cast(is_closed as integer) = 1 as is_closed,
    cast(is_central_relevant as integer) = 1 as is_central,
    cast(responsible_organisational_unit_id as integer) as plant_id,
    cast(creator_organisational_unit_id as integer) as created_by_plant_id,
    lower(context) as source,
    cast(created_on as timestamp) as created_at,
    cast(cast(created_on as timestamp) as date) as created_date
from {{ source('bronze', 'brz_gea_measures') }}
