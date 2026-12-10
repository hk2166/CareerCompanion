-- ============================================================================
-- GTM Outreach Pipeline -- Supabase schema
-- Run this once in the Supabase SQL Editor (see SETUP.md step 3).
-- Safe to re-run: everything is IF NOT EXISTS / idempotent.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- ats_companies: the tracked Greenhouse/Lever/Ashby/etc. boards to poll.
-- Populated once from your local SQLite cache via
-- scripts/migrate_ats_companies.py, then grown by the discover step.
-- ---------------------------------------------------------------------------
create table if not exists ats_companies (
    id           bigserial primary key,
    company_name text not null,
    platform     text not null,
    slug         text not null,
    verified_at  timestamptz default now(),
    unique (platform, slug)
);
create index if not exists idx_ats_platform on ats_companies (platform);

-- ---------------------------------------------------------------------------
-- companies: one row per company we've seen hiring. `outreach_state` is the
-- guard that stops us contacting the same company twice.
-- ---------------------------------------------------------------------------
create table if not exists companies (
    id             bigserial primary key,
    name           text not null unique,
    domain         text,
    domain_method  text,
    outreach_state text not null default 'new',
        -- new | enriched | drafted | contacted | replied | skipped | no_contact
    notes          text,
    first_seen     timestamptz default now(),
    last_updated   timestamptz default now()
);
create index if not exists idx_companies_state on companies (outreach_state);
create index if not exists idx_companies_domain on companies (domain);

-- ---------------------------------------------------------------------------
-- jobs: the postings themselves. `uid` is the scraper's dedupe key, so a
-- posting seen on two runs is stored once.
-- ---------------------------------------------------------------------------
create table if not exists jobs (
    id               bigserial primary key,
    uid              text not null unique,
    company_id       bigint references companies (id) on delete cascade,
    source           text,
    title            text,
    location         text,
    url              text,
    posted_at        text,
    role_category    text,   -- resume track: dev | ai_ml | data | robotics | startup
    seniority_signal text,   -- internship | entry/new-grad | ''
    posting_email    text,
    description      text,
    first_seen       timestamptz default now()
);
create index if not exists idx_jobs_company on jobs (company_id);
-- Additive for databases created before role_category existed (safe to re-run).
alter table jobs add column if not exists role_category text;

-- ---------------------------------------------------------------------------
-- contacts: the CEO / CTO / HR people found per company.
-- `email_source` records which provider resolved the address so you can tell
-- a verified hit from a guessed careers@ fallback.
-- ---------------------------------------------------------------------------
create table if not exists contacts (
    id           bigserial primary key,
    company_id   bigint references companies (id) on delete cascade,
    full_name    text,
    title        text,
    persona      text,   -- ceo | cto | hr | other
    email        text,
    email_source text,   -- enrich | prospeo | guessed | posting
    verified     boolean default false,  -- mail server confirmed the mailbox exists
    linkedin_url text,
    city         text,
    country      text,
    created_at   timestamptz default now(),
    unique (company_id, email)
);
create index if not exists idx_contacts_company on contacts (company_id);
create index if not exists idx_contacts_persona on contacts (persona);

-- ---------------------------------------------------------------------------
-- drafts: Claude's generated emails, awaiting your review.
-- Nothing sends until status flips to 'approved' from the dashboard.
-- ---------------------------------------------------------------------------
create table if not exists drafts (
    id            bigserial primary key,
    contact_id    bigint references contacts (id) on delete cascade,
    company_id    bigint references companies (id) on delete cascade,
    job_id        bigint references jobs (id) on delete set null,
    subject       text not null,
    body          text not null,
    model         text,
    status        text not null default 'pending_review',
        -- pending_review | approved | sent | failed | rejected
        -- | undeliverable (address checked dead, not sent)
        -- | bounced (sent, then found to be a dead address)
    error         text,
    gmail_message_id text,
    created_at    timestamptz default now(),
    reviewed_at   timestamptz,
    sent_at       timestamptz
);
create index if not exists idx_drafts_status on drafts (status);
create index if not exists idx_drafts_company on drafts (company_id);

-- ---------------------------------------------------------------------------
-- runs: one row per pipeline execution, for the dashboard's activity feed.
-- ---------------------------------------------------------------------------
create table if not exists runs (
    id               bigserial primary key,
    started_at       timestamptz default now(),
    finished_at      timestamptz,
    status           text default 'running',  -- running | done | failed
    jobs_fetched     int default 0,
    jobs_matched     int default 0,
    companies_new    int default 0,
    contacts_found   int default 0,
    drafts_created   int default 0,
    log              text
);

-- ---------------------------------------------------------------------------
-- app_settings: single-row config editable from the dashboard, so you can
-- retune tone/offer without a redeploy.
-- ---------------------------------------------------------------------------
create table if not exists app_settings (
    id                 int primary key default 1,
    sender_name        text default '',
    sender_headline    text default '',
    resume_summary     text default '',
    tone_instructions  text default '',
    daily_send_cap     int  default 15,  -- safe cold-outreach volume for a personal Gmail
    auto_draft         boolean default true,
    constraint single_row check (id = 1)
);
insert into app_settings (id) values (1) on conflict (id) do nothing;

-- ---------------------------------------------------------------------------
-- Accounts (hosted copy, APP_SECRET_KEY set). User 1 is the admin and owns
-- everything made before accounts existed. Each user has their own drafts,
-- settings row and Gmail login; jobs, companies and contacts are shared.
-- Ids start at 2 so the app can create the admin as user 1 explicitly.
-- ---------------------------------------------------------------------------
create table if not exists app_users (
    id                     bigint generated by default as identity (start with 2) primary key,
    email                  text not null unique,
    name                   text default '',
    role                   text not null default 'user',   -- admin | user
    password_hash          text not null,
    sender_email           text,
    gmail_app_password_enc text,     -- encrypted with APP_SECRET_KEY, never plain
    disabled               boolean default false,
    created_at             timestamptz default now(),
    last_login_at          timestamptz
);

-- Invite links (kind 'invite') and password-reset links (kind 'reset').
create table if not exists invites (
    id          bigserial primary key,
    token_hash  text not null unique,
    token_enc   text,
    email       text,
    note        text,
    kind        text not null default 'invite',
    user_id     bigint references app_users (id) on delete cascade,
    created_by  bigint,
    created_at  timestamptz default now(),
    expires_at  timestamptz not null,
    used_at     timestamptz,
    used_by     bigint
);

alter table drafts add column if not exists user_id bigint not null default 1;
create index if not exists idx_drafts_user_status on drafts (user_id, status);
alter table runs add column if not exists user_id bigint not null default 1;
-- One settings row per user, keyed by user id (was a single row, id 1).
alter table app_settings drop constraint if exists single_row;

-- ---------------------------------------------------------------------------
-- Convenience view: everything the dashboard's review queue needs in one read.
-- ---------------------------------------------------------------------------
create or replace view draft_queue as
select
    d.id            as draft_id,
    d.subject,
    d.body,
    d.status,
    d.created_at,
    d.error,
    c.full_name     as contact_name,
    c.title         as contact_title,
    c.email         as contact_email,
    c.persona,
    c.verified,
    c.linkedin_url,
    co.name         as company_name,
    co.domain       as company_domain,
    j.title         as job_title,
    j.url           as job_url,
    j.role_category as role_category,
    d.user_id       as user_id
from drafts d
join contacts  c  on c.id  = d.contact_id
join companies co on co.id = d.company_id
left join jobs j  on j.id  = d.job_id;

-- Access for the app's key. Newer Supabase projects no longer give the API
-- roles access to tables created in SQL. The app's secret key acts as
-- service_role (server-side only; it bypasses row-level security), so grant
-- it the tables and view above and their ID sequences. Safe to run again.
grant usage on schema public to service_role;
grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
