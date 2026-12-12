{{ config(post_hook=["{{ primary_key('supplier_id') }}"]) }}
select supplier_id, supplier_name, supplier_country_code, standard_lead_time_days, reliability_score
from {{ ref('stg_suppliers') }}
