#!/usr/bin/env python3
"""Find local businesses with a phone but no website -- retainer/website leads.

Source: OpenStreetMap via the Overpass API (free, no key, legal to query).
Output: a CSV + Markdown call/WhatsApp list in clientscout/leads/, with a
Claude-written opener + pitch angle per lead (skipped if no ANTHROPIC_API_KEY).

    python3 clientscout/scout_local.py --area delhi --category coaching
    python3 clientscout/scout_local.py --area gurgaon --category clinic --limit 40

These owners answer phones and walk-ins, not cold email. The deliverable is a
list YOU call or WhatsApp -- nothing is sent automatically.
"""

import argparse
import csv
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402  (reuse the .env loader + ANTHROPIC key)

LEADS_DIR = Path(__file__).resolve().parent / "leads"
OVERPASS = "https://overpass-api.de/api/interpreter"

# Bounding boxes: (south, west, north, east). Rough NCR slices.
AREAS = {
    "delhi": (28.40, 76.84, 28.88, 77.35),
    "gurgaon": (28.38, 76.95, 28.52, 77.12),
    "noida": (28.49, 77.30, 28.65, 77.55),
    "faridabad": (28.35, 77.25, 28.50, 77.40),
}

# category -> Overpass tag filters (each becomes a node[...] clause)
CATEGORIES = {
    "coaching": ['["office"="educational_institution"]', '["amenity"="coaching"]',
                 '["shop"="tuition"]'],
    "clinic": ['["amenity"="clinic"]', '["amenity"="doctors"]',
               '["healthcare"="clinic"]', '["amenity"="dentist"]'],
    "gym": ['["leisure"="fitness_centre"]', '["sport"="fitness"]'],
    "salon": ['["shop"="hairdresser"]', '["shop"="beauty"]'],
    "shop": ['["shop"="general"]', '["shop"="electronics"]', '["shop"="hardware"]'],
    "restaurant": ['["amenity"="restaurant"]', '["amenity"="cafe"]'],
}

PITCH_HINT = {
    "coaching": "a simple site with course list, timings, and a WhatsApp enquiry button; "
                "optionally an admissions form that drops leads into a sheet",
    "clinic": "an appointment-booking page and Google-Maps-linked info page so patients "
              "stop calling to ask timings",
    "gym": "a membership-plans page with an online enquiry/booking form",
    "salon": "a services + price-list page with WhatsApp booking",
    "shop": "a one-page catalogue with photos and a call/WhatsApp order button",
    "restaurant": "a menu page with an order-on-WhatsApp button and Google listing polish",
}

# Short, natural phrase for the no-AI fallback WhatsApp message (PITCH_HINT is
# descriptive guidance for the model and reads awkwardly if dropped verbatim).
WA_HINT = {
    "coaching": "ek simple website jisme aapke courses, timings aur fees ho, plus ek WhatsApp enquiry button",
    "clinic": "ek simple website with appointment booking aur clinic timings",
    "gym": "ek simple website with membership plans aur online enquiry",
    "salon": "ek simple website with services, price list aur WhatsApp booking",
    "shop": "ek simple one-page website with photos aur call/WhatsApp order button",
    "restaurant": "ek simple menu website with order-on-WhatsApp button",
}


def wa_number(phone):
    """Best-effort Indian mobile -> wa.me digits (country code, no +).
    Returns '' for landlines/malformed so we don't build a dead link."""
    d = re.sub(r"\D", "", phone or "")
    if len(d) == 10:
        d = "91" + d
    elif len(d) == 11 and d.startswith("0"):
        d = "91" + d[1:]
    elif len(d) == 12 and d.startswith("91"):
        pass
    else:
        return ""  # landline (011-...) or unexpected shape -> no WA link
    # Indian mobiles start 6-9 after the 91.
    return d if d[2] in "6789" else ""


def wa_link(phone, text):
    d = wa_number(phone)
    return f"https://wa.me/{d}?text={quote(text)}" if d else ""


def _overpass_query(bbox, category):
    s, w, n, e = bbox
    clauses = "\n".join(f'  node{f}({s},{w},{n},{e});' for f in CATEGORIES[category])
    return f"[out:json][timeout:40];\n(\n{clauses}\n);\nout tags 400;"


def fetch(area, category):
    q = _overpass_query(AREAS[area], category)
    r = requests.post(OVERPASS, data={"data": q}, timeout=90,
                      headers={"User-Agent": "clientscout/0.1 (personal lead research)"})
    r.raise_for_status()
    return r.json().get("elements", [])


def _leads_from(elements):
    """Keep businesses with a phone and NO website -- the real opportunity."""
    out = []
    for el in elements:
        t = el.get("tags", {})
        phone = t.get("phone") or t.get("contact:phone") or t.get("mobile") or ""
        has_site = any(t.get(k) for k in
                       ("website", "contact:website", "url", "contact:facebook", "contact:instagram"))
        name = t.get("name", "").strip()
        if not (name and phone) or has_site:
            continue
        addr = ", ".join(x for x in [t.get("addr:street"), t.get("addr:suburb"),
                                     t.get("addr:city")] if x)
        out.append({"name": name, "phone": phone.strip(), "area_hint": addr,
                    "lat": el.get("lat"), "lon": el.get("lon")})
    # de-dupe by (name, phone)
    seen, uniq = set(), []
    for l in out:
        k = (l["name"].lower(), l["phone"])
        if k not in seen:
            seen.add(k); uniq.append(l)
    return uniq


def _ai_angle(lead, category):
    """Claude writes a one-line opener + specific pitch. Falls back to a
    template if no ANTHROPIC_API_KEY."""
    default_wa = (
        f"Namaste! Main Hemant, ek engineering student Delhi se (agency nahi). "
        f"Main {lead['name']} ke liye {WA_HINT.get(category, 'ek simple website')} "
        f"bana sakta hoon, kam paise mein (₹3-4k around). Agar interest ho toh "
        f"main ek sample bhej doon? No pressure. 🙂")
    if not config.ANTHROPIC_API_KEY:
        return {"opener": f"Namaste, is this {lead['name']}?",
                "pitch": f"Offer {PITCH_HINT.get(category,'a simple website')}.",
                "whatsapp": default_wa}
    import anthropic
    from pydantic import BaseModel

    class Angle(BaseModel):
        opener: str    # for a phone call
        pitch: str     # the specific thing to build
        whatsapp: str  # a complete, ready-to-send WhatsApp message

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    sys_p = (
        "You help a 19-year-old engineering student in Delhi NCR line up small "
        "website/automation retainer clients from local businesses. He contacts "
        "them himself. Produce three things, WARM, respectful, non-salesy, simple "
        "English with a little Hindi: (1) opener = first line of a phone call; "
        "(2) pitch = one sentence naming a SPECIFIC cheap thing he could build; "
        "(3) whatsapp = a COMPLETE ready-to-send WhatsApp message, 3-4 short "
        "lines, that introduces him honestly (student, not an agency), names the "
        "specific build, gives a rough small price, and ends with a soft question. "
        "No fake claims, no 'I saw your website' (they have none). Return JSON "
        "{opener, pitch, whatsapp}.")
    usr = (f"Business: {lead['name']} ({category}). Area: {lead['area_hint'] or 'Delhi NCR'}. "
           f"Suggested build direction: {PITCH_HINT.get(category)}.")
    try:
        resp = client.messages.parse(model=config.ANTHROPIC_MODEL, max_tokens=600,
                                     system=sys_p, messages=[{"role": "user", "content": usr}],
                                     output_format=Angle)
        if resp.stop_reason == "refusal":
            raise RuntimeError("refused")
        a = resp.parsed_output
        clean = lambda s: s.encode().decode("unicode_escape") if "\\u" in s else s
        return {"opener": clean(a.opener.strip()), "pitch": clean(a.pitch.strip()),
                "whatsapp": clean(a.whatsapp.strip())}
    except Exception:
        return {"opener": f"Namaste, is this {lead['name']}?",
                "pitch": f"Offer {PITCH_HINT.get(category,'a simple website')}.",
                "whatsapp": default_wa}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--area", choices=AREAS, default="delhi")
    ap.add_argument("--category", choices=CATEGORIES, default="coaching")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--no-ai", action="store_true", help="skip the Claude pitch angle")
    args = ap.parse_args()

    print(f"Querying OpenStreetMap: {args.category} in {args.area} (no-website ones)...")
    elements = fetch(args.area, args.category)
    leads = _leads_from(elements)[:args.limit]
    print(f"Found {len(leads)} businesses with a phone and no website.")
    if not leads:
        print("Try a different --area or --category, or widen --limit.")
        return

    for i, lead in enumerate(leads, 1):
        angle = ({"opener": "", "pitch": PITCH_HINT.get(args.category, ""), "whatsapp": ""}
                 if args.no_ai else _ai_angle(lead, args.category))
        lead.update(angle)
        lead["wa_link"] = wa_link(lead["phone"], lead.get("whatsapp", ""))
        print(f"  [{i}/{len(leads)}] {lead['name']}"
              f"{'  (no WhatsApp — landline)' if not lead['wa_link'] else ''}")
        if not args.no_ai and config.ANTHROPIC_API_KEY:
            time.sleep(0.3)

    LEADS_DIR.mkdir(exist_ok=True)
    stamp = f"{args.area}_{args.category}"
    csv_path = LEADS_DIR / f"local_{stamp}.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["name", "phone", "area_hint", "opener",
                                          "pitch", "whatsapp", "wa_link", "lat", "lon"])
        w.writeheader()
        w.writerows(leads)

    md_path = LEADS_DIR / f"local_{stamp}.md"
    wa_count = sum(1 for l in leads if l["wa_link"])
    with open(md_path, "w") as f:
        f.write(f"# Local retainer leads — {args.category} in {args.area}\n\n")
        f.write("**How to use:** click the WhatsApp link — it opens WhatsApp with the "
                "message already typed. Read it, tweak if you want, then YOU hit send. "
                "Or call using the opener. Best time: 11am–1pm or 5–7pm. Do ~5 a day, "
                "personally — not a blast. Quote small (₹3–8k build + ₹500–1500/mo "
                f"upkeep) to land the first few.\n\n_{wa_count}/{len(leads)} have a "
                "WhatsApp-able mobile; the rest are landlines (call those)._\n\n")
        for l in leads:
            f.write(f"### {l['name']}\n- 📞 **{l['phone']}**"
                    f"{'  · ' + l['area_hint'] if l['area_hint'] else ''}\n")
            gmaps = f"https://maps.google.com/?q={l['lat']},{l['lon']}" if l.get("lat") else ""
            if gmaps: f.write(f"- 📍 {gmaps}\n")
            if l.get("whatsapp"): f.write(f"- **WhatsApp message:** {l['whatsapp']}\n")
            if l["wa_link"]: f.write(f"- 💬 **[Open in WhatsApp →]({l['wa_link']})** (you send it)\n")
            if l.get("opener"): f.write(f"- **Call opener:** {l['opener']}\n")
            if l.get("pitch"): f.write(f"- **Pitch:** {l['pitch']}\n")
            f.write("\n")

    # A tracker you fill in as you go.
    tracker = LEADS_DIR / f"tracker_{stamp}.csv"
    if not tracker.exists():
        with open(tracker, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["name", "phone", "status",
                                              "contacted_on", "response", "followup_on"])
            w.writeheader()
            for l in leads:
                w.writerow({"name": l["name"], "phone": l["phone"], "status": "todo",
                            "contacted_on": "", "response": "", "followup_on": ""})

    print(f"\nWrote {len(leads)} leads ({wa_count} WhatsApp-able):"
          f"\n  {md_path}\n  {csv_path}\n  {tracker}  (fill this as you contact them)")
    print("Every link is click-to-chat: it opens WhatsApp, YOU press send. Nothing was sent.")


if __name__ == "__main__":
    main()
