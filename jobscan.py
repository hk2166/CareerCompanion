#!/usr/bin/env python3
"""Self-contained local job scraper. No cloud, no API keys, no email.

Fetches early-career engineering roles from a dozen public sources, filters
them to your tracks (software / AI-ML / data / robotics / startup), remembers
what it has already shown you, and writes a filterable HTML report (+ CSV) you
open in your browser.

    python3 jobscan.py                       # fetch, filter, write report
    python3 jobscan.py --open                # ...and open it in the browser
    python3 jobscan.py --location india_or_remote
    python3 jobscan.py --new-only            # only roles not seen before

Optional: put an `ats_companies.csv` next to this file (rows of
`platform,slug`) to also poll specific company boards on Greenhouse / Lever /
Ashby / Workable / SmartRecruiters / Breezy. Without it, the six always-on job
boards are used.
"""

import argparse
import csv
import datetime
import html
import json
import webbrowser
from pathlib import Path

from scraper.fetch import fetch_all, filter_postings

ROOT = Path(__file__).resolve().parent
SEEN_FILE = ROOT / ".jobscan_seen.json"
ATS_FILE = ROOT / "ats_companies.csv"
OUT_HTML = ROOT / "jobs_report.html"
OUT_CSV = ROOT / "jobs.csv"

TRACK_LABELS = {
    "dev": "Software", "ai_ml": "AI / ML", "data": "Data",
    "robotics": "Robotics", "startup": "Startup",
}


def _today():
    return datetime.date.today().isoformat()


def load_seen():
    try:
        return json.loads(SEEN_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_seen(seen):
    SEEN_FILE.write_text(json.dumps(seen))


def load_ats():
    """Optional local list of ATS boards to poll: rows of platform,slug."""
    if not ATS_FILE.exists():
        return []
    out = []
    for row in csv.reader(ATS_FILE.read_text().splitlines()):
        cells = [c.strip() for c in row if c.strip()]
        if len(cells) >= 2 and not cells[0].startswith("#"):
            out.append((cells[0].lower(), cells[1]))
    return out


def build_html(jobs, generated_at):
    """A single self-contained HTML file: embedded data + vanilla-JS filtering
    (no external libraries, so it works opened straight off disk)."""
    tracks = sorted({j["track"] for j in jobs})
    sources = sorted({j["source"] for j in jobs})
    new_count = sum(1 for j in jobs if j["new"])
    # Escape "</" so a scraped "</script>" can't close the inline script tag.
    data_json = json.dumps(jobs).replace("</", "<\\/")

    track_opts = "".join(
        f'<option value="{t}">{html.escape(TRACK_LABELS.get(t, t))}</option>' for t in tracks)
    source_opts = "".join(f'<option value="{html.escape(s)}">{html.escape(s)}</option>' for s in sources)

    template = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job Scan</title>
<style>
 :root{--bg:#0f1115;--panel:#171a21;--border:#2a2f3a;--text:#e6e8ee;--muted:#939aab;
   --accent:#5b8cff;--new:#3fb950;}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--text);
   font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
 header{padding:18px 22px;border-bottom:1px solid var(--border);background:var(--panel);
   position:sticky;top:0;z-index:5}
 h1{font-size:19px;margin:0 0 3px}
 .sub{color:var(--muted);font-size:13px}
 .controls{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
 select,input[type=text]{background:#1e222b;border:1px solid var(--border);color:var(--text);
   border-radius:7px;padding:7px 10px;font:inherit}
 input[type=text]{min-width:220px;flex:1}
 label.chk{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:13px}
 main{padding:14px 22px 60px}
 table{width:100%;border-collapse:collapse;font-size:14px}
 th{text-align:left;color:var(--muted);font-size:12px;text-transform:uppercase;
   letter-spacing:.04em;padding:8px 10px;border-bottom:1px solid var(--border);
   cursor:pointer;user-select:none;position:sticky;top:0;background:var(--bg)}
 td{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:top}
 tr:hover td{background:#141821}
 a{color:var(--accent);text-decoration:none}
 a:hover{text-decoration:underline}
 .tag{display:inline-block;font-size:11px;padding:2px 8px;border-radius:20px;
   border:1px solid var(--border);color:var(--muted);white-space:nowrap}
 .tag.dev{color:#58a6ff;border-color:#1f6feb}
 .tag.ai_ml{color:#bc8cff;border-color:#8957e5}
 .tag.data{color:#3fb950;border-color:#238636}
 .tag.robotics{color:#ff9bce;border-color:#bf4b8a}
 .tag.startup{color:#f0883e;border-color:#bd561d}
 .newbadge{color:var(--new);font-weight:600;font-size:11px}
 .muted{color:var(--muted)}
 #count{color:var(--muted);font-size:13px;margin:10px 0}
</style></head><body>
<header>
 <h1>Job Scan</h1>
 <div class="sub">__GEN__ · __TOTAL__ roles · <span class="newbadge">__NEW__ new</span></div>
 <div class="controls">
  <select id="fTrack"><option value="">All tracks</option>__TRACKS__</select>
  <select id="fSen"><option value="">Any seniority</option>
    <option value="internship">Internship</option>
    <option value="entry/new-grad">Entry / new-grad</option></select>
  <select id="fSource"><option value="">All sources</option>__SOURCES__</select>
  <input type="text" id="fSearch" placeholder="Search company or title...">
  <label class="chk"><input type="checkbox" id="fNew"> New only</label>
  <label class="chk"><input type="checkbox" id="fRemote"> Remote/India only</label>
 </div>
</header>
<main>
 <div id="count"></div>
 <table><thead><tr>
   <th data-k="new">New</th><th data-k="company">Company</th><th data-k="title">Title</th>
   <th data-k="track">Track</th><th data-k="seniority">Seniority</th>
   <th data-k="location">Location</th><th data-k="source">Source</th>
   <th data-k="posted_at">Posted</th>
 </tr></thead><tbody id="rows"></tbody></table>
</main>
<script>
const DATA = __DATA__;
let sortK="new", sortAsc=false;
const $=id=>document.getElementById(id);
function tag(t){return '<span class="tag '+t+'">'+({dev:"Software",ai_ml:"AI / ML",data:"Data",robotics:"Robotics",startup:"Startup"}[t]||t)+'</span>';}
function esc(s){return (s||"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));}
function render(){
 const track=$("fTrack").value, sen=$("fSen").value, src=$("fSource").value,
   q=$("fSearch").value.toLowerCase(), newOnly=$("fNew").checked, remote=$("fRemote").checked;
 let rows=DATA.filter(j=>
   (!track||j.track===track)&&(!sen||j.seniority===sen)&&(!src||j.source===src)&&
   (!newOnly||j.new)&&(!remote||(j.location_signal&&j.location_signal!==""))&&
   (!q||(j.company+" "+j.title).toLowerCase().includes(q)));
 rows.sort((a,b)=>{let x=a[sortK],y=b[sortK];if(x<y)return sortAsc?-1:1;if(x>y)return sortAsc?1:-1;return 0;});
 $("rows").innerHTML=rows.map(j=>'<tr>'+
   '<td>'+(j.new?'<span class="newbadge">NEW</span>':'')+'</td>'+
   '<td>'+esc(j.company)+'</td>'+
   '<td>'+(/^https?:\/\//i.test(j.url||'')?'<a href="'+esc(j.url)+'" target="_blank" rel="noopener">'+esc(j.title)+'</a>':esc(j.title))+'</td>'+
   '<td>'+tag(j.track)+'</td>'+
   '<td class="muted">'+esc(j.seniority||'-')+'</td>'+
   '<td class="muted">'+esc(j.location||j.location_signal||'-')+'</td>'+
   '<td class="muted">'+esc(j.source)+'</td>'+
   '<td class="muted">'+esc((j.posted_at||'').slice(0,10))+'</td>'+
   '</tr>').join('');
 $("count").textContent=rows.length+" shown";
}
document.querySelectorAll("th").forEach(th=>th.onclick=()=>{
 const k=th.dataset.k;if(sortK===k)sortAsc=!sortAsc;else{sortK=k;sortAsc=true;}render();});
["fTrack","fSen","fSource","fSearch","fNew","fRemote"].forEach(id=>{
 $(id).addEventListener("input",render);});
render();
</script></body></html>"""

    return (template
            .replace("__GEN__", html.escape(generated_at))
            .replace("__TOTAL__", str(len(jobs)))
            .replace("__NEW__", str(new_count))
            .replace("__TRACKS__", track_opts)
            .replace("__SOURCES__", source_opts)
            .replace("__DATA__", data_json))


def main():
    ap = argparse.ArgumentParser(description="Local early-career job scraper.")
    ap.add_argument("--location", default="all",
                    choices=["all", "remote", "india", "india_or_remote"],
                    help="location filter (default all = keep everything, tag only)")
    ap.add_argument("--new-only", action="store_true",
                    help="report only roles not seen on a previous run")
    ap.add_argument("--open", action="store_true", help="open the report in your browser")
    args = ap.parse_args()

    ats = load_ats()
    print(f"Fetching from all sources{f' + {len(ats)} ATS boards' if ats else ''}...")
    raw = fetch_all(ats, log=print)
    print(f"Total postings fetched: {len(raw)}")

    matched = filter_postings(raw, location_mode=args.location)
    print(f"Matched the early-career engineering filter: {len(matched)}")

    seen = load_seen()
    today = _today()
    jobs = []
    for m in matched:
        uid = m["uid"]
        is_new = bool(uid) and uid not in seen
        first_seen = seen.get(uid, today)
        if uid:
            seen[uid] = first_seen
        jobs.append({
            "new": is_new,
            "company": m["company_name"],
            "title": m["title"],
            "url": m["url"],
            "track": m["role_category"],
            "seniority": m["seniority_signal"],
            "location": m["location"],
            "location_signal": m["location_signal"],
            "source": m["source"],
            "posted_at": m["posted_at"],
            "first_seen": first_seen,
        })
    save_seen(seen)

    new_n = sum(1 for j in jobs if j["new"])
    by_track = {}
    for j in jobs:
        by_track[j["track"]] = by_track.get(j["track"], 0) + 1
    print(f"New since last run: {new_n} · by track: "
          + ", ".join(f"{k}:{v}" for k, v in sorted(by_track.items())))

    report = [j for j in jobs if j["new"]] if args.new_only else jobs
    # sort newest-first-ish: new flag then title
    report.sort(key=lambda j: (not j["new"], j["company"].lower()))

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        cols = ["new", "company", "title", "track", "seniority", "location",
                "source", "posted_at", "url"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(report)

    generated = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    OUT_HTML.write_text(build_html(report, generated), encoding="utf-8")

    print(f"\nWrote {len(report)} roles:\n  {OUT_HTML}\n  {OUT_CSV}")
    if args.open:
        webbrowser.open(OUT_HTML.as_uri())
    else:
        print(f"Open it: {OUT_HTML.as_uri()}")


if __name__ == "__main__":
    main()
