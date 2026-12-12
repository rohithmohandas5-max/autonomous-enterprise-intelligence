{{ config(post_hook=["{{ primary_key('date_key') }}"], indexes=[{'columns': ['full_date'], 'unique': true}]) }}
-- Calendar dimension covering the warehouse history plus one forecast year.
with bounds as (
    select date '{{ var("history_start_date") }}' as start_date,
           (select max(order_date) from {{ ref('stg_orders') }}) + 366 as end_date
),
days as (
    select generate_series(start_date, end_date, interval '1 day')::date as full_date from bounds
),
holidays as (
    select holiday_date, count(*) as holiday_country_count,
           string_agg(country_code || ': ' || holiday_name, '; ' order by country_code) as holidays
    from {{ ref('stg_public_holidays') }}
    group by 1
),
black_friday as (
    -- fourth Friday of November
    select y, (date_trunc('month', make_date(y, 11, 1))::date
              + ((5 - extract(isodow from make_date(y, 11, 1))::int + 7) % 7) + 21) as bf_date
    from generate_series(2020, 2030) as y
)
select
    to_char(d.full_date, 'YYYYMMDD')::int as date_key,
    d.full_date,
    extract(year from d.full_date)::int as year,
    extract(quarter from d.full_date)::int as quarter,
    extract(month from d.full_date)::int as month,
    to_char(d.full_date, 'Mon') as month_name,
    date_trunc('month', d.full_date)::date as month_start,
    date_trunc('quarter', d.full_date)::date as quarter_start,
    date_trunc('week', d.full_date)::date as week_start,
    extract(week from d.full_date)::int as iso_week,
    extract(isodow from d.full_date)::int as iso_day_of_week,
    to_char(d.full_date, 'Dy') as day_name,
    extract(isodow from d.full_date) in (6, 7) as is_weekend,
    coalesce(h.holiday_country_count, 0) as holiday_country_count,
    h.holidays,
    d.full_date = bf.bf_date as is_black_friday,
    d.full_date between bf.bf_date and bf.bf_date + 3 as is_black_friday_weekend
from days d
left join holidays h on h.holiday_date = d.full_date
left join black_friday bf on bf.y = extract(year from d.full_date)::int
