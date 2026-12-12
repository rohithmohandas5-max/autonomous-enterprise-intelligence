-- depends_on: {{ ref('dim_customer') }}
{{ config(post_hook=["{{ primary_key('customer_id') }}", "{{ foreign_key('customer_id', 'dim_customer', 'customer_id') }}"]) }}
-- RFM segmentation over the trailing 365 days at the data as-of date.
-- Scores are quintiles (5 = best). Segment rules follow common RFM practice.
with as_of as (select max(order_date) as d from {{ ref('fact_orders') }}),
base as (
    select o.customer_id,
           a.d - max(o.order_date) as recency_days,
           count(*) as frequency,
           sum(o.net_revenue) as monetary
    from {{ ref('fact_orders') }} o cross join as_of a
    where o.is_revenue_order and o.order_date > a.d - 365
    group by o.customer_id, a.d
),
scored as (
    select *,
           ntile(5) over (order by recency_days desc) as r_score,
           ntile(5) over (order by frequency, monetary) as f_score,
           ntile(5) over (order by monetary) as m_score
    from base
)
select
    s.customer_id, c.segment as customer_segment, c.region, s.recency_days, s.frequency,
    round(s.monetary, 2) as monetary, s.r_score, s.f_score, s.m_score,
    s.r_score::text || s.f_score::text || s.m_score::text as rfm_code,
    case
        when s.r_score >= 4 and s.f_score >= 4 and s.m_score >= 4 then 'Champions'
        when s.r_score >= 3 and s.f_score >= 4 then 'Loyal'
        when s.r_score >= 4 and s.f_score <= 2 then 'New / Promising'
        when s.r_score = 3 and s.f_score <= 3 then 'Needs Attention'
        when s.r_score <= 2 and s.f_score >= 4 then 'At Risk - High Value'
        when s.r_score <= 2 and s.f_score = 3 then 'At Risk'
        else 'Hibernating'
    end as rfm_segment
from scored s
join {{ ref('dim_customer') }} c using (customer_id)
