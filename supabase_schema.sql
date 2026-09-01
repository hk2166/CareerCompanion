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
    seniority_signal text,
    posting_email    text,
    description      text,
    first_seen       timestamptz default now()
);
create index if not exists idx_jobs_company on jobs (company_id);

-- ---------------------------------------------------------------------------
-- contacts: the CEO / CTO / Growth / HR people found per company.
-- `email_source` records which provider resolved the address so you can tell
-- a verified hit from a guessed careers@ fallback. Enrich.so only -- no
-- second email-finder tier, so a named contact is kept even when no email
-- was revealed for them (email = ''), which is why the uniqueness key below
-- includes full_name: two different named people at the same company can
-- both legitimately have an empty email.
-- ---------------------------------------------------------------------------
create table if not exists contacts (
    id           bigserial primary key,
    company_id   bigint references companies (id) on delete cascade,
    full_name    text,
    title        text,
    persona      text,   -- ceo | cto | growth | hr
    email        text,
    email_source text,   -- enrich | guessed
    verified     boolean default false,
    linkedin_url text,
    city         text,
    country      text,
    created_at   timestamptz default now()
);
create index if not exists idx_contacts_company on contacts (company_id);
create index if not exists idx_contacts_persona on contacts (persona);

-- Migrates existing installs off the old (company_id, email) constraint,
-- which collided when two named-but-emailless contacts shared email=''.
-- Idempotent: safe whether this is a fresh install or a re-run.
alter table contacts drop constraint if exists contacts_company_id_email_key;
do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'contacts_company_id_email_fullname_key'
    ) then
        alter table contacts add constraint contacts_company_id_email_fullname_key
            unique (company_id, email, full_name);
    end if;
end $$;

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
    daily_send_cap     int  default 25,
    auto_draft         boolean default true,
    constraint single_row check (id = 1)
);
insert into app_settings (id) values (1) on conflict (id) do nothing;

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
    j.url           as job_url
from drafts d
join contacts  c  on c.id  = d.contact_id
join companies co on co.id = d.company_id
left join jobs j  on j.id  = d.job_id;
