-- Read-only role: the assistant can read the marts and nothing else.
use role accountadmin;
create role if not exists ai_assistant_ro;
grant usage on warehouse ai_economy_wh to role ai_assistant_ro;
grant usage on database ai_economy to role ai_assistant_ro;
grant usage on schema ai_economy.dbt_david_marts to role ai_assistant_ro;
grant usage on schema ai_economy.dbt_david_semantic to role ai_assistant_ro;
grant select on all tables in schema ai_economy.dbt_david_marts to role ai_assistant_ro;
grant select on future tables in schema ai_economy.dbt_david_marts to role ai_assistant_ro;
grant select on all semantic views in schema ai_economy.dbt_david_semantic to role ai_assistant_ro;
grant select on future semantic views in schema ai_economy.dbt_david_semantic to role ai_assistant_ro;
execute immediate $$
begin
  execute immediate 'grant role ai_assistant_ro to user "' || current_user() || '"';
  return 'ok';
end;
$$;
