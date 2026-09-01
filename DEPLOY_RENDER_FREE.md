# Deploy to Render — Free Tier

How to run this app on Render's **Free** plan instead of Starter. The main
[SETUP.md](SETUP.md) (step 8) assumes Starter ($7/mo); this guide covers the
free-tier differences and workarounds. Everything about credentials (Supabase,
DeepSeek, Google OAuth, enrich.so) is unchanged — do SETUP.md steps 1–6 first
so your local `.env` is fully filled in.

---

## 1. What the free tier actually gives you

| Free plan behavior | What it means for this app |
|---|---|
| Spins down after **15 min with no incoming HTTP requests** | The dashboard "sleeps". Fine — but a pipeline run only survives if traffic keeps arriving (see §4). |
| ~50s–1min cold start on the next request | First dashboard load after idle looks hung. It isn't — wait for it. |
| 750 free instance-hours/month | One service running 24/7 uses ~744 hrs, so a single always-awake free service just fits. |
| 512 MB RAM, 0.1 CPU | Enough for this app — it's I/O-bound (HTTP calls to job boards / APIs), not CPU-bound. Runs are slower than local, not broken. |
| Disk wiped on every deploy/restart | Already handled — all state lives in Supabase, nothing important touches disk. |

**The one real risk:** the pipeline run executes in a background thread inside
the web process. If Render spins the instance down mid-run, the thread dies
with it. §4 explains how to prevent that and what happens if it happens anyway.

---

## 2. Point the config at the free plan

`render.yaml` in this repo says `plan: starter`. For a free deploy, either:

**Option A — edit the blueprint (recommended if using Blueprint deploy):**

```yaml
    plan: free
```

Change that one line, commit, push.

**Option B — skip the blueprint** and create the service by hand (§3), picking
**Free** as the instance type. Render then ignores `render.yaml`'s plan.

---

## 3. Create the service

The repo in this folder is already `git init`-ed. Push it to a **private**
GitHub repo if you haven't (SETUP.md step 8a — including the
"check nothing secret got staged" step; `.env` and `client_secret.json` must
NOT be in the repo).

Then on [render.com](https://render.com):

1. **New → Web Service** → connect GitHub → pick the repo.
2. Settings:

   | Field | Value |
   |---|---|
   | Runtime | Python 3 |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` |
   | Health Check Path | `/health` |
   | Instance Type | **Free** |

   Keep `--workers 1` — the live run log lives in process memory; a second
   worker would show an empty view of the run.

3. **Environment** tab → add every variable from your local `.env`:

   `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DEEPSEEK_API_KEY`,
   `DEEPSEEK_MODEL=deepseek-chat`, `ENRICH_API_KEY`, `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `SENDER_EMAIL`,
   `DASHBOARD_PASSWORD`, `SESSION_SECRET`, `MAX_SENDS_PER_RUN=25`,
   `MAX_CONTACTS_PER_COMPANY=4`, `PYTHON_VERSION=3.11.9`.

   **Do not leave `DASHBOARD_PASSWORD` empty** — on a public URL that means an
   open dashboard that can send email as you.

4. **Create Web Service**. First build takes ~3 minutes. Visit
   `https://<name>.onrender.com` — you should hit the login page.

---

## 4. Free-tier operating rules (read this part)

### Keep the dashboard tab open during a run

While a run is active, the dashboard polls `/run-status` every 2 seconds.
That polling **is** incoming traffic, so the instance can't spin down as long
as the tab stays open. The rule is simple:

> **Click "Run now", then leave that browser tab open until the run log says
> it finished.** Closing the tab mid-run means no traffic → after 15 idle
> minutes Render kills the instance and the run dies with it.

### Use smaller batches

On 0.1 CPU a big run is slow. Set "New companies to enrich" to **5–10** per
run instead of 25. Smaller runs finish faster, waste fewer credits if
something is interrupted, and you were going to review every draft by hand
anyway.

### If a run does get killed

Nothing dangerous happens:

- **No email ever sends without you clicking Approve**, so an interrupted run
  can't send anything.
- Supabase records progress as it goes — companies/contacts already enriched
  are saved and won't be re-paid-for.
- On the next boot the app marks any run still flagged `running` as stale, so
  the dashboard doesn't show a phantom in-progress run. Just click
  **Run now** again.

The only real cost of an interruption is a partially finished batch.

### Cold starts

After 15 idle minutes, the first request takes up to a minute while Render
boots the instance. If the page seems dead, give it 60 seconds before
assuming something is wrong. `/health` waking up ≠ ready to run — wait for
the dashboard to actually render.

### Optional: keep it awake with an external pinger

If cold starts annoy you, a free uptime monitor
([UptimeRobot](https://uptimerobot.com), [cron-job.org](https://cron-job.org))
hitting `https://<name>.onrender.com/health` every 10 minutes keeps the
instance from ever sleeping. One always-awake free service uses ~744 of your
750 free monthly hours — it fits, as long as this is your **only** free
service. This also removes the mid-run kill risk entirely, even with the tab
closed.

---

## 5. Alternative: hybrid mode (often the best free setup)

You don't have to run the pipeline on Render at all. The heavy step works
fine from your Mac against the **same Supabase database**:

```bash
cd /Users/lakshaysharma/Downloads/gtm-job-scraper/outreach-pipeline
.venv/bin/python scripts/run_pipeline.py --limit 10
```

Then use the Render URL only for the light parts — reviewing drafts,
approving, and sending from anywhere (phone included). Review/approve/send
are single quick HTTP requests, which the free tier handles perfectly; only
long unattended runs are awkward on it. Local `.env` and Render environment
are independent copies of the same values — keep them in sync.

---

## 6. Free-tier troubleshooting

| Symptom | Fix |
|---|---|
| Page hangs ~1 min then loads | Normal cold start after idle. Not a bug. |
| Run log stops advancing, run never finishes | Instance was spun down mid-run (tab closed?). Reopen dashboard, wait for boot, click Run now again. Use smaller batches or a pinger (§4). |
| Run very slow vs. local | Expected on 0.1 CPU. Lower "New companies to enrich". |
| Build fails | Set `PYTHON_VERSION=3.11.9` in Environment. |
| Dashboard shows without login | `DASHBOARD_PASSWORD` not set in Render Environment. Fix immediately. |
| Service suspended near month end | You've burned the 750 free hours (usually a pinger + a second free service). Remove one. |
| Out-of-memory / instance restarts during a run | 512 MB limit. Lower the batch size; if it persists, this is the point where Starter earns its $7. |

---

## When to just pay the $7

Free tier is fine for: reviewing/approving/sending, small attended runs,
trying the system out. Upgrade to Starter when you want **unattended** runs
(close the laptop, come back to a full review queue), bigger batches, or
you're tired of babysitting the tab. It's the same service — change Instance
Type in Render settings, no redeploy dance.
