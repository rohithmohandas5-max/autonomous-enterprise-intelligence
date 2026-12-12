{#- Post-hook helpers that turn dbt tables into a constrained star schema. They are used as
    string hooks ("{{ foreign_key(...) }}") so that ref() resolves at run time. dbt rebuilds
    tables with DROP ... CASCADE, so foreign keys are re-created on every build. Models declare
    their FK targets with "-- depends_on:" comments so dbt builds parents first. -#}
{% macro primary_key(columns) -%}
    {#- On rebuilds dbt renames the previous table to <name>__dbt_backup before hooks run; that
        table still owns the "<name>_pk" index name, so release it first. -#}
    {%- set backup = this.incorporate(path={"identifier": this.identifier ~ "__dbt_backup"}) -%}
    alter table if exists {{ backup }} drop constraint if exists {{ this.name }}_pk cascade;
    alter table {{ this }} add constraint {{ this.name }}_pk primary key ({{ columns }})
{%- endmacro %}

{% macro foreign_key(column, ref_model, ref_column) -%}
    alter table {{ this }} add constraint {{ this.name }}_{{ column | replace(',', '_') | replace(' ', '') }}_fk
    foreign key ({{ column }}) references {{ ref(ref_model) }} ({{ ref_column }})
{%- endmacro %}
