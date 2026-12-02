-- Early-access sign-ups and tester feedback, written by northsignal/intake.py.
-- The publishable key (anon role) can add rows and nothing else: no reads, edits or deletes.
-- The owner reads both tables in the Supabase dashboard.

create table public.waitlist (
    id bigint generated always as identity primary key,
    created_at timestamptz not null default now(),
    email text not null unique,
    plan text not null default 'unsure',
    source text not null default 'home',
    constraint waitlist_email_shape check (
        char_length(email) <= 254
        and email = lower(email)
        and email ~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'
    ),
    constraint waitlist_plan check (plan in ('unsure', 'free', 'premium')),
    constraint waitlist_source check (source in ('home', 'pricing'))
);

create table public.feedback (
    id bigint generated always as identity primary key,
    created_at timestamptz not null default now(),
    page text not null default 'other',
    rating smallint,
    message text not null,
    email text,
    constraint feedback_page check (
        page in ('paper', 'backtest', 'analytics', 'strategy-lab', 'home', 'pricing', 'other')
    ),
    constraint feedback_rating check (rating between 1 and 5),
    constraint feedback_message check (char_length(message) between 1 and 2000 and message ~ '[^[:space:]]'),
    constraint feedback_email_shape check (
        email is null or (
            char_length(email) <= 254
            and email = lower(email)
            and email ~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'
        )
    )
);

create index waitlist_created_at on public.waitlist (created_at);
create index feedback_created_at on public.feedback (created_at);

alter table public.waitlist enable row level security;
alter table public.feedback enable row level security;

revoke all on public.waitlist from public, anon, authenticated;
revoke all on public.feedback from public, anon, authenticated;
grant insert (email, plan, source) on public.waitlist to anon, authenticated;
grant insert (page, rating, message, email) on public.feedback to anon, authenticated;

create policy join_waitlist on public.waitlist
    for insert to anon, authenticated
    with check (true);

create policy send_feedback on public.feedback
    for insert to anon, authenticated
    with check (true);

-- At most 20 new rows a minute per table, whoever sends them. The publishable key is
-- public, so this caps what a script calling the REST API directly can add.
-- PostgREST answers SQLSTATE PT429 with HTTP 429.
create function public.north_signal_intake_guard() returns trigger
    language plpgsql
    security definer
    set search_path = ''
as $$
declare
    recent integer;
begin
    execute format(
        'select count(*) from %I.%I where created_at > now() - interval ''1 minute''',
        tg_table_schema, tg_table_name
    ) into recent;
    if recent >= 20 then
        raise sqlstate 'PT429' using message = 'Too many submissions. Try again in a minute.';
    end if;
    return new;
end;
$$;

revoke all on function public.north_signal_intake_guard() from public, anon, authenticated;

create trigger waitlist_intake_guard before insert on public.waitlist
    for each row execute function public.north_signal_intake_guard();

create trigger feedback_intake_guard before insert on public.feedback
    for each row execute function public.north_signal_intake_guard();
