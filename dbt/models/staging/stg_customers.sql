select customer_id, signup_date, country_code, segment, acquisition_channel,
       nullif(acquisition_campaign_id, '') as acquisition_campaign_id,
       email_opt_in,
       signup_date < date '{{ var("history_start_date") }}' as is_legacy
from {{ source('raw', 'customers') }}
