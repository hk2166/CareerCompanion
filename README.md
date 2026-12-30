![CareerCompanion — scheduled job searches and email review on macOS and Windows](docs/overview.svg)

# CareerCompanion

A local dashboard for early-career job searches. Collect openings from multiple boards, find hiring contacts, draft from your CV and review each message. **You decide when to send.** Scheduled searches never send email.

[Setup guide](SETUP.md) · [Contact providers](#contact-providers) · [Sending controls](#reviewing-and-sending) · [Video and launch kit](docs/launch.md) · [MIT license](LICENSE)

## Quick start

Extract the project into a private, writable folder. Use Python 3.11 or 3.12. The Python app needs no Node installation or hosted database.

| Platform | First setup | Open the dashboard |
| --- | --- | --- |
| macOS or Linux, Terminal | `bash setup.sh` | `bash start.sh` |
| Windows, PowerShell | `.\setup.cmd` | `.\start.cmd` |

Windows users can also double-click the two command files. Open [the local dashboard](http://127.0.0.1:8000/) and keep the terminal open. See [setup and troubleshooting](SETUP.md) for a manual install or a search-only start.

1. Choose **Settings → Job sources** and set a location scope. Start with a small search. Uncheck enrichment and drafting to try only the job feeds.
2. For drafting, configure an AI provider during setup. Upload a CV under **Settings → Profile and CV**, review the extracted facts and save.
3. Add a provider from the table below. For delivery, add Gmail accounts and set account, daily and batch limits in **Settings**.
4. Open **Review Queue**, check each recipient and attachment, edit the draft and approve it. Confirm each send batch separately.

The five tracks cover software, AI/ML, data, robotics and startups. To tune matches, see [the keyword filters](scraper/keywords.py). A [starter list](starter/ats_companies.csv) supplies 25 company boards when the local board list is empty. Open **Settings → Company boards** to add, verify, pause or enable boards. The [ATS importer](scripts/add_ats_companies.py) also supports bulk setup.

## Contact providers

**Hunter alone** can find and check addresses. **Apollo + Bouncer** is another complete setup without enrich.so. Enable only the services you want to use. Lookups may consume paid credits.

| Provider | Discovery | Address checks | Optional environment key |
| --- | --- | --- | --- |
| [Apollo](https://docs.apollo.io/reference/people-api-search) | Searches by company domain and role, then [enriches selected IDs](https://docs.apollo.io/reference/bulk-people-enrichment) | No | `APOLLO_API_KEY` |
| [Hunter](https://hunter.io/api-documentation/v2) | Finds named work emails at the company | Yes | `HUNTER_API_KEY` |
| [enrich.so](https://enrich.so/) | Searches and reveals leads | Yes | `ENRICH_API_KEY` |
| [Prospeo](https://prospeo.io/) | Looks up missing emails for named enrich.so leads | No | `PROSPEO_API_KEY` |
| [Bouncer](https://docs.usebouncer.com/api-reference/real-time/verify-email) | No | Yes | `BOUNCER_API_KEY` |

In **Settings → Contact providers**, save keys to the OS keyring and choose a verifier. A dashboard key takes precedence over the environment. **Disable** removes the saved key and suppresses the environment key. **Use environment** clears the override. Environment changes require a restart.

Discovery tries enabled providers in table order to fill recruiter, CEO and CTO roles. If no named contact resolves, the app tries role inboxes such as `careers@`. The queue and CSV identify the source. The Apollo allowance defaults to 25 people per run, including unsuccessful requests. Set it to zero to skip Apollo.

Automatic verification picks the first configured service in this order — enrich.so, Hunter, Bouncer. An explicit choice uses only that provider. Invalid addresses are blocked. Unknown checks leave the message approved for a later attempt. Risky named addresses and catch-all guesses may still be eligible. Review them carefully. No check guarantees delivery.

## Resume editor

The **Resume** page in the dashboard edits your resume live: the form is on the
left, and the real PDF, in a clean one-page resume template,
re-renders on the right as you type. One master list of experience, projects,
certifications and skills feeds all five track variants. Tick an item to put
it on a track, use the arrows to reorder, and write `**bold**` for bold text.
The editor saves locally in `profile/resume_saved.json`.
**Undo last save** restores the previous saved version. A saved or seed
résumé takes priority over the uploaded CV. Generated email PDFs omit the
phone field. Uploaded documents are attached unchanged, so check the exact
file using **Download for review** on a draft.

## Sources and scheduled searches

Per-company ATS boards (Greenhouse, Lever, Ashby, Workable,
SmartRecruiters and Breezy) plus
RemoteOK, WeWorkRemotely, HN "who is hiring", Remotive, Jobicy, The Muse (where its public endpoint is available), **Arbeitnow**, **Himalayas**, and
optional newsletter RSS feeds. Additional feeds cover
[SimplifyJobs internships](https://github.com/SimplifyJobs/Summer2027-Internships),
[new grad roles](https://github.com/SimplifyJobs/New-Grad-Positions),
[Remote First Jobs](https://remotefirstjobs.com/rss/) internships and entry-level jobs,
and [RemoteJobs.org](https://remotejobs.org/developers/api) programming roles.
Developer feeds include [Python.org](https://www.python.org/jobs/), [GolangProjects](https://www.golangprojects.com/) and [FOSS Jobs](https://www.fossjobs.net/). Each posting retains its original job link. Adjust listing limits or enter zero to pause a source in **Settings → Job sources**.

Independent sources run concurrently. Transient network errors and selected server errors get one retry. **Dashboard → Recent runs → Sources and providers** shows per-source errors, retries and posting counts, plus contact sources and provider request success rates. A successful search can return zero matches.

**Settings → Jobs, contacts and drafts** lets you retry companies with no contact. New companies get priority. By default, up to five remaining company slots per run can retry earlier misses after 24 hours, at most twice per company. Each retry may cost provider credits. Companies with contacts or drafts are excluded. Set the retry count to zero to turn retries off.

**Settings → Schedule** saves a recurring search every 6, 12 or 24 hours.
Keep the local server running. You can close the browser. A missed run is
picked up once when the server returns. Search only uses job feeds, while
optional enrichment and drafting can use provider credits on every run.
The scheduler never sends mail.

## Reviewing and sending

- **Settings → Gmail accounts** lets you add, test, update, disable and remove
  accounts without editing `.env`. Use a [Google app password](https://myaccount.google.com/apppasswords).
  New passwords go to the OS keyring. The original SMTP or OAuth login still works.
- Set a rolling 24-hour limit per sender. **Use combined limit** fills the
  overall daily and batch limits from enabled accounts. Click **Save limits**.
  Confirmed batches take turns across the accounts shown on the review page.
  For a single email, choose its sender. The sent and uncertain tabs record
  which account to check. Provider quota errors stop the batch.

- New listings are stored in batches. Drafts use the newest dated posting
  for the company. Ties and undated postings use discovery time. Newsletter
  announcements without a company go to the dashboard for manual review.
- The model drafts a message and the guard checks numbers, names, links,
  formatting and relevance. Flagged drafts get the configured number of
  rewrites (one by default). Remaining issues are shown to the reviewer. Check all facts yourself.
- Approve edited or flagged drafts individually. Bulk approval checks for
  changes to the stored draft and recipient. Approval and sending are separate.
- **Settings → Limits** controls daily volume, emails per batch, and the
  minimum and maximum delay between attempts. Zero daily sends pauses all
  delivery. A batch size of zero pauses only batches. Two zero delays remove
  the extra wait. The overall daily cap resets at midnight UTC. Each account's
  rolling limit applies independently and includes outstanding reservations.
- The queue shows how many attempts fit into your remaining allowance.
  Lowering a cap can stop a running batch. A larger cap never expands a
  confirmed batch. Start each new batch explicitly. Provider limits still apply.
- Settings also controls company and contact lookups, drafts, retries, job
  sources, writing checks, uploads and list sizes. A zero work budget skips
  that step. Zero retries keeps the first attempt. Zero list or CSV limits
  show all results. High volumes may cost more in provider credits.
- Existing MAX_SENDS_PER_RUN and MAX_CONTACTS_PER_COMPANY values in .env
  supply initial defaults. Saved limits take precedence without a restart.
- Each address is checked again before sending. An unavailable check leaves
  the draft approved. If a send is interrupted, check Gmail Sent and resolve
  it in the **sending** or **uncertain** tab before considering a retry.

## Data and privacy

This single-user FastAPI and Jinja app listens on loopback. Keep it there. JSON and JSONL records live in `data/db/`. Back up `data/` and `profile/` privately. Your local history cannot detect outreach from another copy. Check Gmail Sent before your first batch.

Job boards receive search requests. Contact providers receive company details, names or work addresses for the lookups you enable. CV extraction and drafting send relevant text to your configured AI services in `LLM_ORDER`. Gmail receives the final email and attachments. Respect recipients’ preferences, provider terms and account limits.

## Development and releases

Activate the virtual environment and run `python -m pytest -q`. Tests use temporary storage, synthetic profiles and simulated service calls. CI covers Python 3.11 and 3.12 on Ubuntu, macOS and Windows. The optional [Remotion project](promo/) is independent of the app.

From a Git checkout, run `python scripts/build_share_zip.py` to create a source ZIP in the parent folder. Inspect its contents before sharing. Use the default code-only mode for public releases. **Never publish a shared-key ZIP, a personal working folder or a repository history containing private files.** Use a fresh repository initialized from the reviewed source export.

## License

CareerCompanion code is released under [MIT](LICENSE). Bundled [Anime.js](app/static/anime-LICENSE.md) and [CMU Serif fonts](app/resume_fonts/OFL.txt) retain their own notices. The [common word list](app/common_words.txt) combines job-posting terms with a filtered [wordfreq](https://github.com/rspeer/wordfreq) vocabulary under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Third-party APIs, feeds and [Remotion](https://www.remotion.dev/license) have separate terms.
