-- Silver: one row per site.
select
    site_id,
    trim(site_name) as site_name,
    trim(region) as region,
    upper(country) as country
from {{ source('bronze', 'brz_hse_sites') }}
