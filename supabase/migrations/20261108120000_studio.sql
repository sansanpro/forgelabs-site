-- ForgeLabs App Ad Studio: accounts, apps, uploads, hooks, packs and the render queue.
-- Every object is prefixed studio_ so the old lead product's tables are untouched.
-- Safe to run again: tables and columns use IF NOT EXISTS, functions are replaced, and
-- policies are dropped and recreated.
--
-- Who can do what:
--   the browser (authenticated)  reads and edits its own rows; queues work only through
--                                studio_queue(), which checks the pack allowance, and asks
--                                where a job stands with studio_queue_status()
--   the worker (service_role)    claims jobs with studio_claim_job() and reports back with
--                                studio_finish_job() and studio_job_progress()
--
-- Plans: anyone can preview hooks without an account (studio-ai and studio-store, limited by
-- site_try_allow()). An account gets free_packs samples: packs whose videos and images are
-- watermarked (studio_jobs.watermark), with the clean files kept in the studio-clean bucket, which
-- only the worker and the studio-files function can read. Clean packs are paid for one of two ways,
-- both through Stripe (studio-billing, then stripe-webhook):
--   one pack, $15    paid_packs goes up by one (studio_pack_paid), to spend on a new pack or on a
--                    sample's clean files (studio_batches.unlocked); it doesn't expire
--   a subscription   $30 a month for 5 packs or $49 for 10: while subscribed_until is in the
--                    future, packs come out clean, up to plan_packs every 30 days, and every
--                    earlier sample's clean files can be downloaded
-- studio_queue() decides what pays for each pack, in that order: the subscription's month, a bought
-- pack, the free sample. The owner can also set subscribed_until or paid_packs by hand.

-- ── tables ──────────────────────────────────────────────────────────────────

create table if not exists public.studio_accounts (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  free_packs int not null default 1,   -- watermarked sample packs before subscribing; raise it by hand to grant more
  packs_used int not null default 0,
  is_admin boolean not null default false,
  ai_day date,
  ai_calls int not null default 0,
  created_at timestamptz not null default now()
);

create table if not exists public.studio_projects (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name text not null default 'Untitled app' check (char_length(name) between 1 and 80),
  brief jsonb not null default '{}'::jsonb,   -- what the app is: the hook writer and claim check read this
  brand jsonb not null default '{}'::jsonb,   -- colours, app icon
  script jsonb not null default '{}'::jsonb,  -- body scenes, end card, voice, opening
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table public.studio_accounts add column if not exists subscribed_until timestamptz;  -- clean files while in the future
alter table public.studio_accounts add column if not exists plan_packs int not null default 10;  -- clean packs per 30 days while subscribed
alter table public.studio_accounts add column if not exists paid_packs int not null default 0;  -- bought one at a time; never expire
alter table public.studio_accounts add column if not exists stripe_customer text;      -- set by stripe-webhook
alter table public.studio_accounts add column if not exists stripe_subscription text;  -- set by stripe-webhook
create index if not exists studio_accounts_stripe on public.studio_accounts (stripe_customer);
alter table public.studio_projects add column if not exists script jsonb not null default '{}'::jsonb;
create index if not exists studio_projects_owner on public.studio_projects (owner, updated_at desc);

create table if not exists public.studio_assets (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.studio_projects(id) on delete cascade,
  owner uuid not null default auth.uid() references auth.users(id) on delete cascade,
  kind text not null check (kind in ('screen', 'recording', 'icon')),
  -- in the studio-uploads bucket, always under the owner's folder: {owner}/{project}/{file}
  path text not null check (split_part(path, '/', 1) = owner::text),
  label text not null default '' check (char_length(label) <= 80),
  status_bar boolean not null default true,
  width int,
  height int,
  bytes int,
  sort int not null default 0,
  created_at timestamptz not null default now()
);
create index if not exists studio_assets_project on public.studio_assets (project_id, sort);

create table if not exists public.studio_hooks (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.studio_projects(id) on delete cascade,
  owner uuid not null default auth.uid() references auth.users(id) on delete cascade,
  category text not null default 'custom' check (char_length(category) <= 40),
  text text not null check (char_length(text) between 3 and 160),
  benefit text not null default '' check (char_length(benefit) <= 140),
  source text not null default 'user' check (source in ('ai', 'template', 'user')),
  checks jsonb not null default '[]'::jsonb,
  selected boolean not null default false,
  created_at timestamptz not null default now()
);
create index if not exists studio_hooks_project on public.studio_hooks (project_id, created_at);

create table if not exists public.studio_batches (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.studio_projects(id) on delete cascade,
  owner uuid not null default auth.uid() references auth.users(id) on delete cascade,
  spec jsonb not null,
  status text not null default 'draft'
    check (status in ('draft', 'queued', 'running', 'preview_ready', 'done', 'failed')),
  preview jsonb,
  result jsonb,
  error text,
  charged boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists studio_batches_project on public.studio_batches (project_id, created_at desc);
-- A sample whose clean files were bought with one pack (studio_unlock_batch, studio_pack_paid)
alter table public.studio_batches add column if not exists unlocked boolean not null default false;

create table if not exists public.studio_jobs (
  id uuid primary key default gen_random_uuid(),
  batch_id uuid not null references public.studio_batches(id) on delete cascade,
  owner uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('preview', 'pack')),
  status text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  attempts int not null default 0,
  worker text,
  locked_at timestamptz,
  progress text,
  error text,
  created_at timestamptz not null default now(),
  finished_at timestamptz
);
alter table public.studio_jobs add column if not exists started_at timestamptz;  -- when a worker claimed it
-- A sample: the worker watermarks the videos and images and keeps the clean files in studio-clean
alter table public.studio_jobs add column if not exists watermark boolean not null default false;
-- What paid for a pack: the subscription's month, a bought pack, or the free sample
alter table public.studio_jobs add column if not exists paid_with text check (paid_with in ('plan', 'pack', 'sample'));
create index if not exists studio_jobs_queue on public.studio_jobs (status, created_at);
create index if not exists studio_jobs_batch on public.studio_jobs (batch_id, created_at desc);

-- One-pack payments from Stripe, one row per Checkout session, so an event Stripe sends twice
-- only counts once
create table if not exists public.studio_payments (
  session text primary key,
  account uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('pack', 'unlock')),
  batch uuid,
  amount int,   -- cents
  at timestamptz not null default now()
);

-- The workers seen lately, so the app can say when the renderer is off
create table if not exists public.studio_workers (
  name text primary key,   -- host-pid, from engine/worker.py
  seen_at timestamptz not null default now()
);

-- ── every signed-up user gets an account row ────────────────────────────────

create or replace function public.studio_handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.studio_accounts (id, email) values (new.id, new.email) on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists studio_on_auth_user_created on auth.users;
create trigger studio_on_auth_user_created after insert on auth.users
  for each row execute function public.studio_handle_new_user();

insert into public.studio_accounts (id, email)
  select id, email from auth.users on conflict (id) do nothing;

-- ── row level security ─────────────────────────────────────────────────────

alter table public.studio_accounts enable row level security;
alter table public.studio_projects enable row level security;
alter table public.studio_assets enable row level security;
alter table public.studio_hooks enable row level security;
alter table public.studio_batches enable row level security;
alter table public.studio_jobs enable row level security;
alter table public.studio_workers enable row level security;   -- no policies: only the functions below touch it
alter table public.studio_payments enable row level security;  -- no policies: only stripe-webhook writes it

revoke all on public.studio_accounts, public.studio_projects, public.studio_assets, public.studio_hooks,
  public.studio_batches, public.studio_jobs, public.studio_workers, public.studio_payments from anon, authenticated;

grant select on public.studio_accounts to authenticated;
grant select, insert, update, delete on public.studio_projects, public.studio_assets, public.studio_hooks to authenticated;
grant select, delete on public.studio_batches to authenticated;
grant insert (project_id, spec) on public.studio_batches to authenticated;
grant update (spec, updated_at) on public.studio_batches to authenticated;
grant select on public.studio_jobs to authenticated;

drop policy if exists "own account" on public.studio_accounts;
create policy "own account" on public.studio_accounts for select to authenticated using (id = auth.uid());

drop policy if exists "own projects" on public.studio_projects;
create policy "own projects" on public.studio_projects for all to authenticated
  using (owner = auth.uid()) with check (owner = auth.uid());

drop policy if exists "own assets" on public.studio_assets;
create policy "own assets" on public.studio_assets for all to authenticated
  using (owner = auth.uid())
  with check (owner = auth.uid() and exists (select 1 from public.studio_projects p where p.id = project_id and p.owner = auth.uid()));

drop policy if exists "own hooks" on public.studio_hooks;
create policy "own hooks" on public.studio_hooks for all to authenticated
  using (owner = auth.uid())
  with check (owner = auth.uid() and exists (select 1 from public.studio_projects p where p.id = project_id and p.owner = auth.uid()));

drop policy if exists "own batches: read" on public.studio_batches;
create policy "own batches: read" on public.studio_batches for select to authenticated using (owner = auth.uid());
drop policy if exists "own batches: create" on public.studio_batches;
create policy "own batches: create" on public.studio_batches for insert to authenticated
  with check (owner = auth.uid() and exists (select 1 from public.studio_projects p where p.id = project_id and p.owner = auth.uid()));
-- the spec can't change while the worker is using it
drop policy if exists "own batches: edit" on public.studio_batches;
create policy "own batches: edit" on public.studio_batches for update to authenticated
  using (owner = auth.uid() and status not in ('queued', 'running')) with check (owner = auth.uid());
drop policy if exists "own batches: delete" on public.studio_batches;
create policy "own batches: delete" on public.studio_batches for delete to authenticated
  using (owner = auth.uid() and status not in ('queued', 'running'));

drop policy if exists "own jobs" on public.studio_jobs;
create policy "own jobs" on public.studio_jobs for select to authenticated using (owner = auth.uid());

-- ── queueing work: the only way a browser creates a job ────────────────────

create or replace function public.studio_queue(p_batch uuid, p_kind text)
returns public.studio_jobs language plpgsql security definer set search_path = public as $$
declare
  b public.studio_batches;
  a public.studio_accounts;
  j public.studio_jobs;
  n int;
  paid boolean;
  pay text;   -- what pays for a pack: 'plan', 'pack' or 'sample'
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  if p_kind not in ('preview', 'pack') then raise exception 'bad_kind'; end if;
  insert into studio_accounts (id, email) values (auth.uid(), auth.jwt() ->> 'email') on conflict (id) do nothing;

  select * into b from studio_batches where id = p_batch and owner = auth.uid() for update;
  if not found then raise exception 'not_found'; end if;
  if exists (select 1 from studio_jobs where batch_id = p_batch and status in ('queued', 'running')) then
    raise exception 'already_queued';
  end if;
  n := jsonb_array_length(coalesce(b.spec -> 'hooks', '[]'::jsonb));
  if n < 1 or n > 5 then raise exception 'hooks_1_to_5'; end if;
  -- Every video in a pack opens with its own hook, so a pack compares three to five different ones.
  -- Hooks are the same when only case, spacing or punctuation differ (engine/worker.py same_hook).
  if p_kind = 'pack' and n < 3 then raise exception 'pack_needs_3_hooks'; end if;
  if (select count(distinct regexp_replace(lower(h ->> 'say'), '[^[:alnum:]]+', '', 'g'))
        from jsonb_array_elements(b.spec -> 'hooks') h) < n then
    raise exception 'hooks_must_differ';
  end if;

  select * into a from studio_accounts where id = auth.uid() for update;
  paid := a.is_admin or coalesce(a.subscribed_until > now(), false);
  -- One account can't fill the queue: there is a single renderer, and everyone waits behind it
  if not a.is_admin and (select count(*) from studio_jobs
                          where owner = auth.uid() and status in ('queued', 'running')) >= 2 then
    raise exception 'too_many_queued';
  end if;
  if p_kind = 'preview' then
    select count(*) into n from studio_jobs
      where owner = auth.uid() and kind = 'preview' and created_at > now() - interval '1 day';
    if n >= 40 and not a.is_admin then raise exception 'preview_limit'; end if;
  -- A pack: the subscription's month first (its packs in the last 30 days, failed ones not
  -- counted), then a bought pack, then the free sample, which is the only watermarked one
  elsif paid and (a.is_admin or (select count(*) from studio_jobs
                                  where owner = auth.uid() and paid_with = 'plan' and status <> 'failed'
                                    and created_at > now() - interval '30 days') < a.plan_packs) then
    pay := 'plan';
  elsif a.paid_packs > 0 then
    pay := 'pack';
    update studio_accounts set paid_packs = paid_packs - 1 where id = auth.uid();
  elsif not paid and a.packs_used < a.free_packs then
    pay := 'sample';
    update studio_accounts set packs_used = packs_used + 1 where id = auth.uid();
  elsif paid then
    raise exception 'plan_packs_used';
  else
    raise exception 'no_packs_left';
  end if;
  if pay in ('pack', 'sample') then update studio_batches set charged = true where id = p_batch; end if;

  update studio_batches set status = 'queued', error = null, updated_at = now() where id = p_batch;
  insert into studio_jobs (batch_id, owner, kind, watermark, paid_with)
    values (p_batch, auth.uid(), p_kind, coalesce(pay = 'sample', false), pay) returning * into j;
  return j;
end $$;

-- ── the worker's side ──────────────────────────────────────────────────────

-- A job is finished only while it's running and, when p_worker is given, only by the worker
-- that holds it: a worker that went quiet and came back can't overwrite a pack another worker
-- finished, or refund one that went through. Returns whether the report was used.
drop function if exists public.studio_finish_job(uuid, boolean, jsonb, text);  -- the version before p_worker
create or replace function public.studio_finish_job(p_job uuid, p_ok boolean, p_result jsonb, p_error text,
                                                    p_worker text default null)
returns boolean language plpgsql security definer set search_path = public as $$
declare
  j public.studio_jobs;
  b public.studio_batches;
begin
  update studio_jobs set status = case when p_ok then 'done' else 'failed' end, error = p_error,
         progress = null, finished_at = now()
   where id = p_job and status = 'running' and (p_worker is null or worker = p_worker)
   returning * into j;
  if not found then return false; end if;
  select * into b from studio_batches where id = j.batch_id for update;
  if p_ok and j.kind = 'preview' then
    update studio_batches set preview = p_result, status = 'preview_ready', error = null, updated_at = now() where id = j.batch_id;
  elsif p_ok then
    update studio_batches set result = p_result, status = 'done', error = null, updated_at = now() where id = j.batch_id;
  else
    update studio_batches set status = 'failed', error = p_error, updated_at = now() where id = j.batch_id;
    -- a pack that failed is given back: a bought pack, or the sample (a subscription's isn't counted)
    if j.kind = 'pack' and b.charged then
      if j.paid_with = 'pack' then
        update studio_accounts set paid_packs = paid_packs + 1 where id = j.owner;
      else
        update studio_accounts set packs_used = greatest(0, packs_used - 1) where id = j.owner;
      end if;
      update studio_batches set charged = false where id = j.batch_id;
    end if;
  end if;
  return true;
end $$;

-- A worker says what it can do in p_features. Only one that can watermark ('watermark') gets a
-- sample, so a worker running older code never hands an account a clean pack it hasn't paid for.
drop function if exists public.studio_claim_job(text);  -- the version before p_features
create or replace function public.studio_claim_job(p_worker text, p_features text[] default '{}')
returns setof public.studio_jobs language plpgsql security definer set search_path = public as $$
declare
  j public.studio_jobs;
begin
  insert into studio_workers (name, seen_at) values (p_worker, now())
    on conflict (name) do update set seen_at = now();
  delete from studio_workers where seen_at < now() - interval '1 day';

  -- Jobs whose worker vanished three times are given up on, and refunded
  for j in select * from studio_jobs
            where status = 'running' and locked_at < now() - interval '20 minutes' and attempts >= 3 loop
    perform studio_finish_job(j.id, false, null, 'The render stopped before it finished. Try again.');
  end loop;

  select * into j from studio_jobs
   where (status = 'queued' or (status = 'running' and locked_at < now() - interval '20 minutes'))
     and (not watermark or 'watermark' = any(p_features))
   order by created_at
   limit 1
   for update skip locked;
  if not found then return; end if;
  update studio_jobs set status = 'running', attempts = attempts + 1, worker = p_worker, locked_at = now(),
         started_at = now(), progress = 'Starting'
   where id = j.id returning * into j;
  update studio_batches set status = 'running', updated_at = now() where id = j.batch_id;
  return next j;
end $$;

create or replace function public.studio_job_progress(p_job uuid, p_text text)
returns void language sql security definer set search_path = public as $$
  update studio_jobs set progress = left(p_text, 200), locked_at = now() where id = p_job and status = 'running';
  update studio_workers set seen_at = now() where name = (select worker from studio_jobs where id = p_job);
$$;

-- Where a queued job stands, for the app: the jobs that run before it, how many workers are on,
-- and a rough wait until it's done, from the last week's render times
create or replace function public.studio_queue_status(p_job uuid)
returns jsonb language plpgsql stable security definer set search_path = public as $$
declare
  j public.studio_jobs;
  n_workers int;
  n_previews int;
  n_packs int;
  t_preview float;
  t_pack float;
begin
  select * into j from studio_jobs where id = p_job and owner = auth.uid();
  if not found then return null; end if;
  select count(*) into n_workers from studio_workers where seen_at > now() - interval '3 minutes';
  select count(*) filter (where kind = 'preview'), count(*) filter (where kind = 'pack')
    into n_previews, n_packs
    from studio_jobs
   where id <> j.id and (status = 'running' or (status = 'queued' and created_at < j.created_at));
  -- Until there's a week of history: about what the render PC takes (docs/PLAN.md, "Render capacity")
  select coalesce(avg(extract(epoch from finished_at - started_at)) filter (where kind = 'preview'), 15),
         coalesce(avg(extract(epoch from finished_at - started_at)) filter (where kind = 'pack'), 165)
    into t_preview, t_pack
    from studio_jobs
   where status = 'done' and started_at is not null and finished_at > now() - interval '7 days';
  return jsonb_build_object('ahead', n_previews + n_packs, 'workers', n_workers,
    'wait_s', round((n_previews * t_preview + n_packs * t_pack) / greatest(n_workers, 1)
                    + case when j.kind = 'pack' then t_pack else t_preview end));
end $$;

-- ── one pack at a time ─────────────────────────────────────────────────────

-- A one-pack payment, from stripe-webhook: onto the sample it was bought for (p_batch), or else a
-- pack to spend later. Returns false when this Checkout session was already counted.
create or replace function public.studio_pack_paid(p_session text, p_account uuid, p_batch uuid, p_amount int)
returns boolean language plpgsql security definer set search_path = public as $$
begin
  insert into studio_payments (session, account, kind, batch, amount)
  values (p_session, p_account, case when p_batch is null then 'pack' else 'unlock' end, p_batch, p_amount)
  on conflict (session) do nothing;
  if not found then return false; end if;
  if p_batch is not null then
    update studio_batches set unlocked = true where id = p_batch and owner = p_account and result ? 'clean';
    if found then return true; end if;
  end if;
  insert into studio_accounts (id) values (p_account) on conflict (id) do nothing;
  update studio_accounts set paid_packs = paid_packs + 1 where id = p_account;
  return true;
end $$;

-- Spending a bought pack on a sample's clean files, from the Studio
create or replace function public.studio_unlock_batch(p_batch uuid)
returns boolean language plpgsql security definer set search_path = public as $$
declare
  a public.studio_accounts;
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  select * into a from studio_accounts where id = auth.uid() for update;
  if not found or a.paid_packs < 1 then raise exception 'no_paid_packs'; end if;
  update studio_batches set unlocked = true
   where id = p_batch and owner = auth.uid() and not unlocked and result ? 'clean';
  if not found then raise exception 'not_found'; end if;
  update studio_accounts set paid_packs = paid_packs - 1 where id = auth.uid();
  return true;
end $$;

-- ── AI calls: a daily allowance per account ────────────────────────────────

create or replace function public.studio_ai_allow()
returns boolean language plpgsql security definer set search_path = public as $$
declare
  a public.studio_accounts;
begin
  if auth.uid() is null then return false; end if;
  insert into studio_accounts (id, email) values (auth.uid(), auth.jwt() ->> 'email') on conflict (id) do nothing;
  update studio_accounts
     set ai_calls = case when ai_day = current_date then ai_calls + 1 else 1 end, ai_day = current_date
   where id = auth.uid() returning * into a;
  if a.is_admin then return true; end if;
  -- A ceiling across every account as well, so a wave of new sign-ups can't run up the AI bill
  if (select coalesce(sum(ai_calls), 0) from studio_accounts where ai_day = current_date) > 2000 then
    return false;
  end if;
  return a.ai_calls <= 60;
end $$;

revoke all on function public.studio_queue(uuid, text), public.studio_finish_job(uuid, boolean, jsonb, text, text),
  public.studio_claim_job(text, text[]), public.studio_job_progress(uuid, text), public.studio_ai_allow(),
  public.studio_queue_status(uuid), public.studio_handle_new_user(), public.studio_pack_paid(text, uuid, uuid, int),
  public.studio_unlock_batch(uuid) from public, anon, authenticated;
grant execute on function public.studio_queue(uuid, text), public.studio_ai_allow(), public.studio_queue_status(uuid),
  public.studio_unlock_batch(uuid) to authenticated;
grant execute on function public.studio_pack_paid(text, uuid, uuid, int) to service_role;
grant execute on function public.studio_finish_job(uuid, boolean, jsonb, text, text), public.studio_claim_job(text, text[]),
  public.studio_job_progress(uuid, text) to service_role;

-- ── storage: uploads and finished packs, each user in their own folder ─────

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('studio-uploads', 'studio-uploads', false, 52428800,
        array['image/png', 'image/jpeg', 'image/webp', 'video/mp4', 'video/quicktime'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

insert into storage.buckets (id, name, public, file_size_limit)
values ('studio-renders', 'studio-renders', false, 52428800)
on conflict (id) do update set public = false;

-- The clean files of samples. No policies on purpose: accounts can't read them, only the service
-- role can (the worker writes them, studio-files signs them for a subscribed owner).
insert into storage.buckets (id, name, public, file_size_limit)
values ('studio-clean', 'studio-clean', false, 52428800)
on conflict (id) do update set public = false;

drop policy if exists "studio uploads: read own" on storage.objects;
create policy "studio uploads: read own" on storage.objects for select to authenticated
  using (bucket_id = 'studio-uploads' and (storage.foldername(name))[1] = auth.uid()::text);
drop policy if exists "studio uploads: add own" on storage.objects;
create policy "studio uploads: add own" on storage.objects for insert to authenticated
  with check (bucket_id = 'studio-uploads' and (storage.foldername(name))[1] = auth.uid()::text);
drop policy if exists "studio uploads: change own" on storage.objects;
create policy "studio uploads: change own" on storage.objects for update to authenticated
  using (bucket_id = 'studio-uploads' and (storage.foldername(name))[1] = auth.uid()::text);
drop policy if exists "studio uploads: delete own" on storage.objects;
create policy "studio uploads: delete own" on storage.objects for delete to authenticated
  using (bucket_id = 'studio-uploads' and (storage.foldername(name))[1] = auth.uid()::text);
drop policy if exists "studio renders: read own" on storage.objects;
create policy "studio renders: read own" on storage.objects for select to authenticated
  using (bucket_id = 'studio-renders' and (storage.foldername(name))[1] = auth.uid()::text);
