-- Silver: hours worked, one row per site per month.
select
    site_id,
    cast(work_month as date) as work_month,
    cast(hours_worked as integer) as hours_worked
from {{ source('bronze', 'brz_hse_hours_worked') }}
