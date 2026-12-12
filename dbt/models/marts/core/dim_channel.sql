{{ config(post_hook=["{{ primary_key('channel_code') }}"]) }}
select channel_code, channel_name, channel_type, description
from {{ ref('stg_sales_channels') }}
