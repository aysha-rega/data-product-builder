-- One row per plant per month in slv_gea_working_hours (without needing dbt_utils).
select plant_id, work_month, count(*) as rows_for_it
from {{ ref('slv_gea_working_hours') }}
group by 1, 2
having count(*) > 1
