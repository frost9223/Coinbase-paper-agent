# Step 3e: portfolio sync validation

The paper simulator's optional cloud save writes to `public.paper_portfolios` on the Supabase project `frosty-ecosystem` (`pdxcigtypxjrkkhwnirx`), straight from the browser with the user's Supabase session. Row-level security and column grants are the only thing between one user and another user's portfolio.

## What is proven locally

`tests/test_supabase_policies.py` applies `supabase/migrations/20261123002147_add_paper_portfolios.sql` verbatim to a throwaway PostgreSQL database. It adds a minimal stand-in for Supabase's auth schema: `auth.users`, and an `auth.uid()` that reads `request.jwt.claim.sub`. It runs in the QA runner's PostgreSQL stage and is skipped without `NORTH_TEST_PG_URL`. The tests prove that:

- a signed-in user reads and writes only their own row
- a user can't insert a row for another user (row-level security), can't update another user's row (0 rows, including an update with no WHERE clause, which only the UPDATE policy can stop), can't change `user_id`, and can't delete their row (no grants)
- `anon` has no access at all
- pairs other than BTC-USD and ETH-USD are rejected by the check constraint
- a save made with a stale `revision` changes nothing, which is what the browser's conflict retry relies on

Known and accepted: a user can set their own row's `revision` to any value. That only affects their own conflict detection.

## Hosted drift check (read-only)

Run through the Supabase connector's `execute_sql`, catalog SELECTs only. No credentials or connection strings go in this repository.

### Drift check queries (read-only)

```sql
-- 1. Policies
select policyname, cmd, roles::text, qual, with_check
from pg_policies where schemaname = 'public' and tablename = 'paper_portfolios' order by policyname;

-- 2. Table and column privileges for the client roles
select 'table' as level, grantee, privilege_type, null as column_name
from information_schema.table_privileges
where table_schema = 'public' and table_name = 'paper_portfolios' and grantee in ('anon', 'authenticated', 'PUBLIC')
union all
select 'column', grantee, privilege_type, column_name
from information_schema.column_privileges
where table_schema = 'public' and table_name = 'paper_portfolios' and grantee in ('anon', 'authenticated', 'PUBLIC')
order by 1, 2, 3, 4;

-- 3. Row-level security flag and constraints
select c.relrowsecurity, c.relforcerowsecurity, con.conname, pg_get_constraintdef(con.oid) as definition
from pg_class c join pg_namespace n on n.oid = c.relnamespace
left join pg_constraint con on con.conrelid = c.oid
where n.nspname = 'public' and c.relname = 'paper_portfolios' order by con.conname;
```

### Result on 2026-11-29: no drift

| Check | Migration says | Hosted has |
|---|---|---|
| Row-level security | enabled | `relrowsecurity = true` (not forced, as in the migration) |
| `read_own_paper_portfolio` | SELECT to authenticated, `auth.uid() = user_id` | same |
| `create_own_paper_portfolio` | INSERT to authenticated, check `auth.uid() = user_id` | same |
| `update_own_paper_portfolio` | UPDATE to authenticated, using and check `auth.uid() = user_id` | same |
| `authenticated` grants | SELECT on the table; INSERT (user_id, portfolios); UPDATE (portfolios, revision) | same; no DELETE |
| `anon` and `PUBLIC` grants | none | none |
| Constraints | primary key `user_id`; FK to `auth.users` on delete cascade; `revision > 0`; BTC-USD/ETH-USD object-or-null check | same |

Not checked: `service_role`, which bypasses row-level security by Supabase's design and is never sent to the browser. The table held 1 row at the time of the check. Its contents were not read.
