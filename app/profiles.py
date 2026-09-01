"""Hemant's five candidate profiles -- one per resume track.

Each matched posting is tagged with a role track by scraper.filter.role_category
(robotics / ai_ml / data / dev / startup), and the drafter writes the outreach
email from the matching profile below. This is what makes the tool speak to a
robotics lead about perception work and to a data team about EDA and pipelines,
using the same real background framed for the role.

These summaries are the ONLY source of truth the drafter may use about Hemant
(the system prompt forbids inventing anything), so they are drawn straight from
the resumes in resume_assets/ -- concrete projects, tools, and results, no
padding. Edit here to retune what the AI can say; nothing is invented at draft
time. The dashboard Settings profile, if filled, layers on top (see
profile_for_category).
"""

NAME = "Hemant Yadav"

# Shared context every track can lean on.
EDUCATION = (
    "B.Tech in AI/ML at Newton School of Technology (ADYPU), Pune, with a "
    "parallel Data Science program at IIT Madras (2024-2028)."
)
# Deliberately sequential framing ("interning at X; before that, Y") -- an
# email must NEVER present two internships as concurrent, and should mention
# at most one employer anyway. Enforced in app/drafter.py's system prompt and
# deterministically in app/guard.py via the employer list below.
EXPERIENCE = (
    "Interning as an SDE + Hardware Intern at InboxKit, an email "
    "infrastructure and deliverability platform. Before that, an AI Engineer "
    "internship at GPU.NET: Python/Spring Boot backend services, PostgreSQL "
    "data flows, REST APIs and LLM-backed features with Docker."
)

# Employers from the resumes. A drafted email may name AT MOST ONE of these
# (the most relevant), and must never present any two roles as held at the
# same time. app/guard.py flags a draft that names two or more.
CURRENT_EMPLOYER = "InboxKit"
OTHER_EMPLOYERS = ["GPU.NET", "The MA Studio"]
ALL_EMPLOYERS = [CURRENT_EMPLOYER] + OTHER_EMPLOYERS

# Track -> resume PDF, so a later version can attach the right file.
RESUME_FILES = {
    "dev": "resume_assets/Resume-Dev.pdf",
    "ai_ml": "resume_assets/Resume-AI&ML.pdf",
    "data": "resume_assets/Resume-Data.pdf",
    "robotics": "resume_assets/Resume-Robotics.pdf",
    "startup": "resume_assets/ResumeStartup.pdf",
}

PROFILES = {
    "dev": {
        "headline": "Software engineer (B.Tech AI/ML student) - backend, "
                    "full-stack and automation with Python, FastAPI, React and TypeScript",
        "summary": (
            "Software engineer and B.Tech AI/ML student who takes products from "
            "idea to deployment. " + EXPERIENCE + " Ships full-stack work end to "
            "end: PixaByte, a FastAPI + React + TypeScript app that converts video "
            "into optimized binary frames and generates Arduino-ready code for "
            "ESP32 displays (FFmpeg, Server-Sent Events, Docker, PostgreSQL); "
            "LiveSync, an automated ETL pipeline aggregating 48+ sources into one "
            "analytics platform; and Evenizer, an event-management platform with "
            "reporting dashboards. Strong in Python, JavaScript/TypeScript, React, "
            "Node/Express, FastAPI, SQL/PostgreSQL, Docker and Git/GitHub Actions. "
            + EDUCATION
        ),
    },
    "ai_ml": {
        "headline": "AI/ML engineer - computer vision, LLMs and edge AI with "
                    "PyTorch, OpenCV and RAG; B.Tech AI/ML student",
        "summary": (
            "AI/ML engineer focused on getting machine learning into real, usable "
            "products rather than notebooks. " + EXPERIENCE + " Projects: VoiceForge, "
            "a local, zero-config desktop app for voice cloning and fine-tuning "
            "(PyTorch, faster-whisper, librosa) that runs transcription and "
            "synthesis fully on-device; DocuAssist-Agent, a RAG system over "
            "documents with FAISS, vector embeddings and the Gemini API; "
            "PyHandControl, real-time gesture control with OpenCV and MediaPipe; "
            "and Robotics Navigation AI, a YOLOv8 detector fine-tuned to 91.4% "
            "mAP@0.5 and optimized for edge with ONNX and INT8 (up to 4x CPU "
            "speedup). Skilled in PyTorch, scikit-learn, OpenCV, RAG, NLP, vector "
            "databases and the OpenAI/Gemini APIs. " + EDUCATION
        ),
    },
    "data": {
        "headline": "Data science / analytics - EDA, SQL, Pandas and dashboards; "
                    "B.Tech AI/ML student",
        "summary": (
            "Data-focused engineer who turns messy datasets into decisions. "
            "Projects: a Student Mental Health Burnout analysis over 10,000+ "
            "records (Python, Pandas, NumPy, SQL) with EDA, feature-correlation "
            "and statistical testing surfaced through Matplotlib/Seaborn "
            "dashboards; LiveSync, an ETL pipeline aggregating 48+ sources with "
            "trend analysis and automated reporting; and a Salary Distribution "
            "analysis end to end from cleaning to KPI insights. Completed "
            "Deloitte Australia's data analytics simulation (Forage). " + EXPERIENCE
            + " Strong in Python, Pandas, NumPy, SQL/PostgreSQL, EDA, statistics "
            "and data visualization. " + EDUCATION
        ),
    },
    "robotics": {
        "headline": "Robotics / perception + embedded - computer vision, ONNX "
                    "edge AI and ESP32; B.Tech AI/ML student",
        "summary": (
            "Robotics-minded engineer working where AI meets hardware. Projects: "
            "Robotics Navigation AI, a YOLOv8 detector fine-tuned on ~4,000 images "
            "to 91.4% mAP@0.5 with pinhole-camera distance estimation and ONNX + "
            "INT8 edge optimization (~4x CPU speedup); PixaByte, a video-to-ESP32 "
            "OLED/TFT display pipeline; PyHandControl, gesture control with OpenCV "
            "and MediaPipe; a Wireless RF Experimentation System on ESP32 + "
            "NRF24L01; and competition robots (RoboSoccer Bot, Pick-and-Grab "
            "Robot) where he led the technical team on motion control, sensor "
            "integration and real-time decision logic. Skilled in Python, PyTorch, "
            "OpenCV, ONNX and embedded C on ESP32/Arduino. " + EDUCATION
        ),
    },
    "startup": {
        "headline": "Builder / founding-engineer type - ships AI products fast "
                    "across full-stack and ML; B.Tech AI/ML student",
        "summary": (
            "Product-minded builder who ships AI products end to end and thrives "
            "in fast-moving teams where ownership and speed matter. " + EXPERIENCE
            + " Has built and shipped Robotics Navigation AI (edge-optimized "
            "computer vision), PixaByte (full-stack FastAPI/React/TypeScript with "
            "ESP32 hardware), VoiceForge (local voice AI), DocuAssist-Agent (RAG), "
            "Sahayak (a multilingual AI teaching assistant) and LiveSync (a 48+ "
            "source data pipeline). Comfortable owning features from idea to "
            "deployment with Python, FastAPI, React/TypeScript, PyTorch, LLMs and "
            "Docker, and contributes to open source (FOSSIA, AsyncAPI). " + EDUCATION
        ),
    },
}

# Human-readable labels for logs / dashboard.
TRACK_LABELS = {
    "dev": "Software / Full-stack",
    "ai_ml": "AI / ML",
    "data": "Data science / Analytics",
    "robotics": "Robotics / Embedded",
    "startup": "Startup / Founding",
}


def profile_for_category(category, settings=None):
    """Return the effective candidate profile for a role track:
        {name, headline, resume_summary, extra_notes, tone_instructions, resume_file}

    The track profile above is the base. Anything filled into the dashboard
    Settings layers on top: a Settings name/headline overrides the track's, a
    Settings resume_summary is carried as extra_notes (added context, not a
    replacement, so the per-resume framing is preserved), and tone_instructions
    always apply. This keeps the five-resume behaviour while letting Hemant add
    global context or tweak tone without touching code.
    """
    base = PROFILES.get(category) or PROFILES["dev"]
    name = NAME
    headline = base["headline"]
    extra_notes = ""
    tone = ""

    if settings:
        if (settings.get("sender_name") or "").strip():
            name = settings["sender_name"].strip()
        if (settings.get("sender_headline") or "").strip():
            headline = settings["sender_headline"].strip()
        if (settings.get("resume_summary") or "").strip():
            extra_notes = settings["resume_summary"].strip()
        tone = (settings.get("tone_instructions") or "").strip()

    return {
        "name": name,
        "headline": headline,
        "resume_summary": base["summary"],
        "extra_notes": extra_notes,
        "tone_instructions": tone,
        "resume_file": RESUME_FILES.get(category, ""),
        "track_label": TRACK_LABELS.get(category, category),
    }
