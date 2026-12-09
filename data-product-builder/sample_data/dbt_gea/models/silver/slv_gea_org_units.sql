-- Silver: one row per organisational unit (the group, a division or a plant), with its parent.
select
    cast(id as integer) as org_unit_id,
    trim(name) as org_unit_name,
    cast(nullif(cast(parent_org_id as string), '') as integer) as parent_org_unit_id,
    case cast(level as integer) when 1 then 'group' when 2 then 'division' else 'plant' end as org_level,
    cast(lft as integer) as lft,
    cast(rgt as integer) as rgt
from {{ source('bronze', 'brz_gea_org_units') }}
