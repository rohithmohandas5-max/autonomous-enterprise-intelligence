select channel_code, channel_name, channel_type, description
from {{ source('raw', 'sales_channels') }}
