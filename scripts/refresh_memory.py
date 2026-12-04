#!/usr/bin/env python3
"""Refresh profile/candidate_memory.md's GitHub-projects block from the live API.

    python3 scripts/refresh_memory.py            # sync github.com/your-github-username
    python3 scripts/refresh_memory.py otheruser  # different username

Everything outside the github-projects markers is left untouched -- edit the
rest of the memory file by hand whenever you like.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import memory  # noqa: E402


def main():
    username = sys.argv[1] if len(sys.argv) > 1 else None
    ok, detail = memory.sync_github(username)
    print(("OK: " if ok else "FAILED: ") + detail)
    if ok:
        print(f"Memory file: {memory.MEMORY_FILE}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
