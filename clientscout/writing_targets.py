#!/usr/bin/env python3
"""Paid technical-writing programs to pitch, matched to Hemant's projects.

This is a curated list (dev-content programs that pay and openly invite
pitches), not scraped outreach -- pitching these is welcome, not spam. It
writes a Markdown brief with, per program, the real "write for us" URL, the
pay range, and a Claude-generated article angle drawn from your actual GitHub
projects (candidate_memory.md) so each pitch is specific.

    python3 clientscout/writing_targets.py

Highest $/hour of everything in clientscout. One accepted tutorial ($100-400)
beats a week of cold job emails.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402

LEADS_DIR = Path(__file__).resolve().parent / "leads"

# Programs known to pay writers and to accept pitches. Verify the URL/rate
# before pitching -- these move. Rates are indicative per published guidelines.
PROGRAMS = [
    {"name": "Twilio (TwilioQuest / blog)", "pay": "$500/post",
     "url": "https://www.twilio.com/en-us/blog/contribute", "fit": "APIs, Python, automation"},
    {"name": "DigitalOcean Write for DOnations", "pay": "$300-400/tutorial",
     "url": "https://www.digitalocean.com/community/pages/write-for-digitalocean",
     "fit": "Docker, FastAPI, deployment, Python"},
    {"name": "Draft.dev", "pay": "$300-600/article",
     "url": "https://draft.dev/write", "fit": "backend, data, DevOps, ML infra"},
    {"name": "LogRocket blog", "pay": "$350+/article",
     "url": "https://blog.logrocket.com/become-a-logrocket-guest-author/",
     "fit": "React, TypeScript, frontend, Node"},
    {"name": "Honeypot / hackernoon paid", "pay": "$100-300",
     "url": "https://hackernoon.com/", "fit": "AI/ML, projects, dev culture"},
    {"name": "Semaphore", "pay": "$300+/article",
     "url": "https://semaphoreci.com/blog/write-for-semaphore",
     "fit": "CI/CD, Docker, testing, Python"},
    {"name": "Auth0 / Okta developer blog", "pay": "paid guest",
     "url": "https://developer.auth0.com/", "fit": "auth, OAuth, APIs, security"},
    {"name": "CodeProject / freeCodeCamp News", "pay": "exposure->paid gigs",
     "url": "https://www.freecodecamp.org/news/how-to-write-for-freecodecamp/",
     "fit": "beginner-friendly ML/CV/RAG tutorials"},
    {"name": "Real Python (technical reviewer/author)", "pay": "paid",
     "url": "https://realpython.com/write-for-us/", "fit": "Python, data, ML"},
    {"name": "Kodeco (ex-raywenderlich)", "pay": "$250+/tutorial",
     "url": "https://www.kodeco.com/about/writers", "fit": "mobile, Android, cross-platform"},
]


def _angles(memory_text):
    """Claude proposes 6 concrete article titles from your real projects,
    each mapped to a program fit. Falls back to a hand list if no key."""
    fallback = [
        "Build a RAG document Q&A with FAISS + FastAPI (from DocuAssist) -> DigitalOcean/Draft.dev",
        "Fine-tuning YOLOv8 for edge with ONNX + INT8, 4x CPU speedup (from Robotics Nav AI) -> Draft.dev/Semaphore",
        "Real-time hand-gesture control with OpenCV + MediaPipe (from PyHandControl) -> freeCodeCamp/Hackernoon",
        "Video-to-ESP32 display pipeline with FFmpeg + SSE (from PixaByte) -> Twilio/DigitalOcean",
        "An ETL pipeline aggregating 48+ sources, cleanly (from LiveSync) -> Draft.dev/Semaphore",
        "Local, private voice cloning with faster-whisper (from VoiceForge) -> Hackernoon/Real Python",
    ]
    if not config.ANTHROPIC_API_KEY:
        return fallback
    import anthropic
    from pydantic import BaseModel
    from typing import List

    class Angles(BaseModel):
        titles: List[str]

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    sys_p = ("Propose 6 specific, publishable technical-tutorial titles a student "
             "could write from HIS OWN listed projects, each ending with ' -> ' and "
             "the type of dev-content program that fits it. Concrete and honest -- "
             "only topics his projects actually demonstrate. Return JSON {titles: [...]}.")
    try:
        resp = client.messages.parse(model=config.ANTHROPIC_MODEL, max_tokens=700,
                                     system=sys_p,
                                     messages=[{"role": "user", "content": memory_text[:4000]}],
                                     output_format=Angles)
        if resp.stop_reason == "refusal":
            return fallback
        return resp.parsed_output.titles or fallback
    except Exception:
        return fallback


def main():
    from app import memory
    angles = _angles(memory.load_memory())

    LEADS_DIR.mkdir(exist_ok=True)
    path = LEADS_DIR / "writing_targets.md"
    with open(path, "w") as f:
        f.write("# Paid technical-writing targets\n\n")
        f.write("Pitch these directly -- they invite guest authors. Send a 3-line "
                "pitch: the specific title, why you (link the GitHub repo), and a "
                "one-para outline. One accepted tutorial ($100-400) beats a week of "
                "cold job emails.\n\n## Article angles from your projects\n\n")
        for a in angles:
            f.write(f"- {a}\n")
        f.write("\n## Programs (verify URL + rate before pitching)\n\n")
        f.write("| Program | Pay | Fits your | Pitch at |\n|---|---|---|---|\n")
        for p in PROGRAMS:
            f.write(f"| {p['name']} | {p['pay']} | {p['fit']} | {p['url']} |\n")
        f.write("\n**Order to pitch:** Draft.dev and DigitalOcean first (highest "
                "acceptance for well-scoped tutorials), then Semaphore/LogRocket by "
                "topic fit. Track who you pitched so you follow up in a week.\n")

    print(f"Wrote {path}")
    print(f"{len(PROGRAMS)} programs, {len(angles)} article angles from your projects.")


if __name__ == "__main__":
    main()
