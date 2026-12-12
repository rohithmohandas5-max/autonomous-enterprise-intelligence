-- Source: Nager.Date public holiday API (real data); only nationwide holidays are kept.
select distinct holiday_date, country_code, holiday_name
from {{ source('raw', 'public_holidays') }}
where is_global
