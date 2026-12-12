select country_code, country_name, region, standard_delivery_days
from {{ source('raw', 'geography') }}
