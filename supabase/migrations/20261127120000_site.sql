-- The public site's own data: visit counts, the paid-plans waitlist, how often a visitor without
-- an account tries the Studio, and messages from the contact form. Safe to run again.
--
-- Visits: a count of page views, sign-ups and packs, and where the visitor came from. Nothing
-- is stored in the visitor's browser and no cookie is set. assets/visit.js sends the page, the
-- host of the site that sent the visitor and any utm_ tags in the link. A visitor is a hash of
-- their IP address and browser with a salt that changes daily, and the old salt is deleted, so
-- one visitor can be counted within a day but not followed from day to day. The IP address
-- itself is never stored. supabase/launch-report.sql reads it.
--
-- Who can do what:
--   the browser (anon, authenticated)  calls site_visit() and site_waitlist_join(), nothing else
--   the edge functions (service_role)  call site_try_allow() and site_message_add(), passing on
--                                      the visitor's IP address and browser, which they see
--   the owner                          reads the tables in the SQL editor

create table if not exists public.site_salts (
  for_day date primary key,
  salt text not null
);

create table if not exists public.site_visits (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  visitor text not null,   -- sha256 of the day's salt, IP address and user agent
  event text not null default 'view' check (event in ('view', 'signup', 'pack')),
  path text not null,
  referrer text,           -- host only, and only when it's another site
  utm_source text,
  utm_medium text,
  utm_campaign text
);
create index if not exists site_visits_at on public.site_visits (at);
create index if not exists site_visits_visitor on public.site_visits (visitor, at);

-- No policies or grants: the browser can't read or write these tables directly
alter table public.site_salts enable row level security;
alter table public.site_visits enable row level security;
revoke all on public.site_salts, public.site_visits from anon, authenticated;

-- A visitor for today: the hash of the day's salt, their IP address and browser
create or replace function public.site_visitor(p_ip text, p_ua text)
returns text language plpgsql security definer set search_path = public as $$
declare
  s text;
begin
  select salt into s from site_salts where for_day = current_date;
  if not found then
    insert into site_salts (for_day, salt) values (current_date, gen_random_uuid()::text) on conflict (for_day) do nothing;
    delete from site_salts where for_day < current_date;
    select salt into s from site_salts where for_day = current_date;
  end if;
  return encode(sha256(convert_to(s || '|' || coalesce(p_ip, '') || '|' || coalesce(p_ua, ''), 'UTF8')), 'hex');
end $$;

create or replace function public.site_visit(p_path text, p_ref text default null,
                                             p_utm jsonb default '{}'::jsonb, p_event text default 'view')
returns void language plpgsql security definer set search_path = public as $$
declare
  h json := coalesce(nullif(current_setting('request.headers', true), ''), '{}')::json;
  ip text := trim(split_part(coalesce(h ->> 'x-forwarded-for', h ->> 'cf-connecting-ip', ''), ',', 1));
  v text;
begin
  if p_event not in ('view', 'signup', 'pack') then return; end if;
  v := site_visitor(ip, h ->> 'user-agent');
  -- A script hammering this from one address stops being counted
  if (select count(*) from site_visits where visitor = v and at > now() - interval '1 hour') >= 200 then return; end if;
  insert into site_visits (visitor, event, path, referrer, utm_source, utm_medium, utm_campaign)
  values (v, p_event, left(coalesce(nullif(p_path, ''), '/'), 200), nullif(left(lower(p_ref), 100), ''),
          nullif(left(p_utm ->> 'source', 100), ''), nullif(left(p_utm ->> 'medium', 100), ''),
          nullif(left(p_utm ->> 'campaign', 100), ''));
end $$;

revoke all on function public.site_visit(text, text, jsonb, text) from public;
grant execute on function public.site_visit(text, text, jsonb, text) to anon, authenticated;

-- ── the paid-plans waitlist ────────────────────────────────────────────────
-- One row per email, from the pricing section's form. The owner emails the list when plans open.

create table if not exists public.site_waitlist (
  email text primary key,
  note text,
  at timestamptz not null default now()
);
alter table public.site_waitlist enable row level security;
revoke all on public.site_waitlist from anon, authenticated;

create or replace function public.site_waitlist_join(p_email text, p_note text default null)
returns boolean language plpgsql security definer set search_path = public as $$
declare
  e text := lower(trim(coalesce(p_email, '')));
begin
  if char_length(e) > 254 or e !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then return false; end if;
  -- A script filling the list with made-up addresses stops after a couple of hundred an hour
  if (select count(*) from site_waitlist where at > now() - interval '1 hour') >= 200 then return false; end if;
  insert into site_waitlist (email, note) values (e, nullif(left(trim(coalesce(p_note, '')), 200), ''))
    on conflict (email) do nothing;
  return true;
end $$;

revoke all on function public.site_waitlist_join(text, text) from public;
grant execute on function public.site_waitlist_join(text, text) to anon, authenticated;

-- ── trying the Studio without an account ───────────────────────────────────
-- studio-store and studio-ai answer visitors without an account (a store import, five hooks and
-- their claim check), which costs AI calls, so each is counted: per visitor a day, and across all
-- visitors a day. Rows older than two days are deleted as new ones come in.

create table if not exists public.site_tries (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  visitor text not null,   -- site_visitor(): a hash, never the IP address
  kind text not null check (kind in ('store', 'ai'))
);
create index if not exists site_tries_visitor on public.site_tries (visitor, kind, at);
create index if not exists site_tries_at on public.site_tries (at);
alter table public.site_tries enable row level security;
revoke all on public.site_tries from anon, authenticated;

create or replace function public.site_try_allow(p_ip text, p_ua text, p_kind text)
returns boolean language plpgsql security definer set search_path = public as $$
declare
  v text;
  -- A try is one store import, then two or three AI calls (five hooks, their claim check, a new idea)
  per_visitor int := case p_kind when 'store' then 10 else 15 end;
  per_day int := case p_kind when 'store' then 2000 else 500 end;
begin
  if p_kind not in ('store', 'ai') then return false; end if;
  v := site_visitor(p_ip, p_ua);
  delete from site_tries where at < now() - interval '2 days';
  if (select count(*) from site_tries where kind = p_kind and at > now() - interval '1 day') >= per_day then return false; end if;
  -- Without an IP address every visitor would look alike, so only the daily total applies
  if coalesce(p_ip, '') <> '' and (select count(*) from site_tries
        where visitor = v and kind = p_kind and at > now() - interval '1 day') >= per_visitor then
    return false;
  end if;
  insert into site_tries (visitor, kind) values (v, p_kind);
  return true;
end $$;

-- ── the contact form and subscription requests ─────────────────────────────
-- site-contact stores each message here, then emails it to the owner. A subscription request comes
-- from a signed-in account (account is set, and email is the account's own).

create table if not exists public.site_messages (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  kind text not null default 'contact' check (kind in ('contact', 'subscribe')),
  email text not null,
  account uuid,
  page text,
  message text not null default '',
  visitor text not null,
  emailed boolean not null default false
);
create index if not exists site_messages_at on public.site_messages (at);
alter table public.site_messages enable row level security;
revoke all on public.site_messages from anon, authenticated;

-- Returns the message's id, or null when it was refused (a bad address, or too many)
create or replace function public.site_message_add(p_ip text, p_ua text, p_kind text, p_email text,
                                                   p_account uuid, p_page text, p_message text)
returns bigint language plpgsql security definer set search_path = public as $$
declare
  e text := lower(trim(coalesce(p_email, '')));
  v text := site_visitor(p_ip, p_ua);
  id_ bigint;
begin
  if p_kind not in ('contact', 'subscribe') or char_length(e) > 254 or e !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then return null; end if;
  if (select count(*) from site_messages where at > now() - interval '1 day') >= 200 then return null; end if;
  if (select count(*) from site_messages where visitor = v and at > now() - interval '1 hour') >= 5 then return null; end if;
  insert into site_messages (kind, email, account, page, message, visitor)
  values (p_kind, e, p_account, nullif(left(coalesce(p_page, ''), 200), ''), left(coalesce(p_message, ''), 4000), v)
  returning id into id_;
  return id_;
end $$;

revoke all on function public.site_visitor(text, text), public.site_try_allow(text, text, text),
  public.site_message_add(text, text, text, text, uuid, text, text) from public, anon, authenticated;
grant execute on function public.site_try_allow(text, text, text),
  public.site_message_add(text, text, text, text, uuid, text, text) to service_role;
