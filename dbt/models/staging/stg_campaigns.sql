select campaign_id, campaign_name, marketing_channel, target_region, objective, campaign_type,
       start_date, end_date, planned_budget
from {{ source('raw', 'campaigns') }}
