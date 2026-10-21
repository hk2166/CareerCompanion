# LinkedIn connections and outreach

Everything runs from the **LinkedIn** page of the dashboard (`./start.sh`, then
LinkedIn in the nav). It drives a real Chromium window on your machine and
streams that window's screen into the dashboard.

1. **Scrape** your 1st-degree connections into `data/linkedin_connections.csv`.
2. **Match** founders / CXOs by headline.
3. **Find emails** for the matches (enrich.so).
4. **Draft** one LinkedIn DM per person (Claude), checked by the same guard as the emails.
5. **Approve** the drafts you'd really send (edit them inline).
6. **Send**: the browser sends approved DMs one at a time, slowly, up to a daily cap.

Nothing is ever sent without step 5.

## Setup (once)

```bash
.venv/bin/pip install playwright==1.64.0     # the env start.sh runs; kept out of requirements.txt for Render
.venv/bin/python -m playwright install chromium
```

Press **Connect LinkedIn** and sign in once in the window that opens (2FA is
fine). The session is saved in `.linkedin_profile/` (gitignored; it's effectively
your logged-in LinkedIn, never share or commit it). No password is stored.

## The live view

The dashboard shows Chromium's screen (Chrome DevTools screencast) in a window
with the cursor drawn on top, plus a click ripple. The cursor is drawn by the
dashboard from the positions the automation moves to; nothing is injected into
LinkedIn's page. Keep the Chromium window open (it can be behind other windows).

## Emails (enrich.so, `ENRICH_API_KEY`)

For each matched connection: the company domain is guessed from the headline
(`find_domain`, free), then **Email Finder** (`POST /email-finder`, first + last
name + domain) for a work email; if none, **personal email by LinkedIn URL**
(`POST /linkedin-to-personal-email`). Each costs 10 credits only when found;
every address then gets the 1-credit validity check your email pipeline already
uses, and dead ones are dropped. Results land in the CSV's `email`,
`email_source` (work / personal) and `email_status` columns.

## DMs

Short chats, not letters: about 40 words in three paragraphs, and **each
paragraph is sent as its own chat message**, a few seconds apart:

1. a greeting on its own ("Hi Simon" / "Hey Simon"),
2. one line on why them plus one project that fits their space,
3. one varied ask.

Founders first, **one person per company**, never anyone at your own employers,
no employer names, no sign-off. The guard flags invented numbers or links,
clichés, length, and any 8-word phrase copied from another recent message
(LinkedIn notices the same text sent over and over). Flagged drafts stay out of
"Approve all unflagged". Edit a draft in place; blank lines separate the parts.

**Start outreach** (above the matched list) works on the current filter chip: it
drafts enough for today's remaining slots, then waits for your review, or, with
"Review every message before it's sent" switched off in Safety, approves the
unflagged drafts and starts sending.

## Who qualifies (1+ year of experience, finished degree)

On by default (Safety → "Only people with a finished degree and real work
experience"). Only people who qualify get a draft, and everyone is re-checked on
their profile right before a message is sent.

- **Headline first (free):** "Student", "Intern", "Aspiring", "Final year", or a
  graduation year still to come ("NIT '27") rules a person out without a visit.
- **Profile check:** **Check profiles** (step 2) reads up to 30 profiles per click,
  20-60 s apart, at most 40 a day, only in sending hours. It scrolls to the
  Experience and Education sections like a reader would.
- **Experience:** months of non-internship roles, overlaps merged, only from
  standalone date lines. Year-only dates count as little as possible ("2026 – 2026"
  is one month). Minimum 12 months (adjustable).
- **Degree:** a bachelor's or higher that has ended (a year-only end counts from
  June), a degree listed without dates, or a university entry of 3+ finished years
  with no degree name. A degree still running means "still studying". High school
  and short programmes don't count.
- Results land in the CSV (`eligible`, `eligibility_note`, `exp_months`, `degree`,
  `checked_at`) and the "1+ yr & degree" column. Someone skipped at send time shows
  the reason, with **Send anyway**.

## Message history

Every part is saved with its time the moment it's sent (shown as chat bubbles
under **Sent**). If a send stops halfway, the parts already out are recorded and
a retry continues from the next part, so the greeting is never sent twice.
Before typing, the existing chat is read: if you already have a conversation
with that person, nothing is sent; it's shown under "Earlier in this chat" in
the Failed tab with a **Send anyway** button. (This reads LinkedIn's message
list by its class names, so it's best effort if LinkedIn changes them.)

## Sending

Per person: open the profile, check the name matches, skim it, click Message,
confirm the chat is with that person, check for an earlier conversation, then
for each part: type it at a human pace, check it matches what you approved,
pause, Send, and record it once the box clears; wait 2.5-8 s, then the next part. Between people: a random gap (Safety settings, default 90-240 s), sometimes a
scroll through the feed.

How many go out is the smallest of three limits, all in Safety:
- **Sending hours**: only Mon-Fri 10:00-19:00 by default; checked before every
  person, and sending stops when the window closes.
- **Weekly cap**: at most 50 in any rolling 7 days.
- **Warm-up**: 5 a day at first, 2 more for each earlier day you've sent, up
  to the daily cap (default 15), so a new routine ramps up over about a week.

It also stops on any checkpoint / restriction / limit page, after 3 failures in
a row, or when you press Stop, and it doesn't even open the browser when none
of the limits allow a send. A message is never retried automatically, so nobody gets it twice.

## Files (all in gitignored `data/`)

| file | what |
|---|---|
| `linkedin_connections.csv` | every connection, match, company guess, email |
| `linkedin_messages.json` | the DM queue: draft / approved / sent / failed / skipped |
| `linkedin_outreach.json` | daily cap and gap settings |
| `linkedin_session.json` | whether the saved session last checked out |

## CLI

```bash
python scripts/scrape_linkedin_connections.py --login        # sign in once
python scripts/scrape_linkedin_connections.py --limit 200    # scrape
python scripts/scrape_linkedin_connections.py --rescore --roles "founder,cto"   # re-filter, no browser
```

## Risk

Automating LinkedIn is against its User Agreement, and messaging is what it
watches most closely. Human-like input, low volume and long random gaps lower
the odds of a restriction; nothing makes automation undetectable, and the cursor
you see on the dashboard changes nothing LinkedIn can observe. The account at
risk is the one you job-hunt with: keep the cap low (15/day or less), don't run
it every day, and stop if LinkedIn shows any warning.
