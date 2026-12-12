{{ config(post_hook=["{{ primary_key('country_code') }}"]) }}
select country_code, country_name, region, standard_delivery_days
from {{ ref('stg_geography') }}
