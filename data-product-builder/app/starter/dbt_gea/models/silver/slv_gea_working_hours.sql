-- Silver: one row per plant per month: people, hours worked (own staff, temporary, external), injuries and lost days.
select
    cast(organisational_unit_id as integer) as plant_id,
    trim(organisational_unit_name) as plant_name,
    trim(org_level_2_name) as division,
    cast(time_of_accident as date) as work_month,
    cast(amount_employee as decimal(15, 2)) as employees,
    cast(amount_wh_own_staff as decimal(15, 2)) as hours_own_staff,
    cast(amount_wh_temporary_worker as decimal(15, 2)) as hours_temporary_workers,
    cast(amount_wh_external_person as decimal(15, 2)) as hours_external,
    cast(amount_wh_own_staff as decimal(15, 2)) + cast(amount_wh_temporary_worker as decimal(15, 2))
        + cast(amount_wh_external_person as decimal(15, 2)) as hours_worked,
    cast(event_count as integer) as injuries,
    cast(loss_day_count as decimal(15, 2)) as lost_days
from {{ source('bronze', 'brz_gea_working_hours') }}
