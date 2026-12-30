"""Windows console setup and loopback-only dashboard launcher."""
import getpass
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser

from app import config
from scripts.envfile import set_value


def setup():
    print("AI is optional for search. Select a provider to parse a CV and draft emails.")
    print("1. Anthropic   2. OpenAI   3. DeepSeek   Enter to skip")
    choices = {"1": "ANTHROPIC", "2": "OPENAI", "3": "DEEPSEEK"}
    while (choice := input("Provider: ").strip()):
        if choice not in choices:
            print("Enter 1, 2 or 3, or leave blank.")
            continue
        provider = choices[choice]
        field = provider + "_API_KEY"
        if getattr(config, field):
            print("Existing key kept.")
        else:
            key = getpass.getpass("API key (hidden, Enter to skip): ").strip()
            if key:
                set_value(config.ENV_FILE, field, key)
        model = input("Model name (Enter keeps the default): ").strip()
        if model:
            set_value(config.ENV_FILE, provider + "_MODEL", model)
        break
    print("Add Gmail and contact providers in Settings. See SETUP.md for details.")


def ready(url):
    try:
        with urllib.request.urlopen(url + "/health", timeout=1) as response:
            return json.load(response) == {"status": "ok"}
    except (ValueError, OSError):
        return False


def start():
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    if not 1 <= port <= 65535:
        sys.exit("Choose a PORT between 1 and 65535.")
    url = f"http://127.0.0.1:{port}"
    if ready(url):
        webbrowser.open(url)
        return

    def open_when_ready():
        for _ in range(60):
            if ready(url):
                webbrowser.open(url)
                break
            time.sleep(.25)

    print(f"Open {url} in your browser. Press Ctrl+C to stop.")
    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=port,
                proxy_headers=False, access_log=False)


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        setup()
    elif sys.argv[1:] == ["start"]:
        start()
    else:
        sys.exit("Run setup.cmd or start.cmd.")
