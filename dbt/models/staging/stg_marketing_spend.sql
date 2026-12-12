select campaign_id, spend_date, spend_usd, impressions, clicks
from {{ source('raw', 'marketing_spend') }}
