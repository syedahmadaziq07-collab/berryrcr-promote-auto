-- Review and test on staging before applying. Separate from the legacy promo tables.
begin;
create table public.approved_channel_posts (
 id uuid primary key,
 owner_id bigint not null references public.bot_users(id),
 channel_id bigint not null check (channel_id < 0),
 body text not null check (char_length(body) between 1 and 4000),
 scheduled_at timestamptz not null,
 created_at timestamptz not null default now(),
 state text not null default 'pending' check (state in ('pending','claimed','sent','cancelled','expired','authorization_failed','delivery_unconfirmed')),
 claimed_at timestamptz,
 finished_at timestamptz,
 message_id bigint
);
create unique index approved_channel_one_outstanding on public.approved_channel_posts(owner_id)
 where state in ('pending','claimed');
create index approved_channel_due on public.approved_channel_posts(scheduled_at) where state = 'pending';
alter table public.approved_channel_posts enable row level security;
revoke all on public.approved_channel_posts from public, anon, authenticated;
grant select, insert, update on public.approved_channel_posts to service_role;
-- Conditional UPDATE gives the worker a single atomic claim even under concurrency.
create function public.claim_approved_channel_post(p_id uuid)
returns setof public.approved_channel_posts
language sql security invoker set search_path = ''
as $$
 update public.approved_channel_posts set state='claimed', claimed_at=now()
 where id=p_id and state='pending' and scheduled_at<=now()
 returning *;
$$;
revoke all on function public.claim_approved_channel_post(uuid) from public, anon, authenticated;
grant execute on function public.claim_approved_channel_post(uuid) to service_role;
commit;
