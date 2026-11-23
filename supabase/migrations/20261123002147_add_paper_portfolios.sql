create table public.paper_portfolios (
    user_id uuid primary key references auth.users (id) on delete cascade,
    portfolios jsonb not null,
    revision integer not null default 1 check (revision > 0),
    constraint supported_paper_products check (
        jsonb_typeof(portfolios) = 'object'
        and (portfolios - 'BTC-USD' - 'ETH-USD') = '{}'::jsonb
        and coalesce(jsonb_typeof(portfolios -> 'BTC-USD'), 'null') in ('object', 'null')
        and coalesce(jsonb_typeof(portfolios -> 'ETH-USD'), 'null') in ('object', 'null')
    )
);

alter table public.paper_portfolios enable row level security;

revoke all on public.paper_portfolios from public, anon, authenticated;
grant select on public.paper_portfolios to authenticated;
grant insert (user_id, portfolios) on public.paper_portfolios to authenticated;
grant update (portfolios, revision) on public.paper_portfolios to authenticated;

create policy read_own_paper_portfolio on public.paper_portfolios
    for select to authenticated
    using ((select auth.uid()) = user_id);

create policy create_own_paper_portfolio on public.paper_portfolios
    for insert to authenticated
    with check ((select auth.uid()) = user_id);

create policy update_own_paper_portfolio on public.paper_portfolios
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);
