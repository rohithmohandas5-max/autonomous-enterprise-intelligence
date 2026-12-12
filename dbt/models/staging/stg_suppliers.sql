select supplier_id, supplier_name, supplier_country_code, standard_lead_time_days,
       reliability_score::numeric(5, 3) as reliability_score
from {{ source('raw', 'suppliers') }}
