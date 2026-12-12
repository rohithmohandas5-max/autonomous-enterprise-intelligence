{{ config(post_hook=["{{ primary_key('marketing_channel') }}"]) }}
select marketing_channel, channel_group, is_paid, description
from {{ ref('marketing_channel_reference') }}
