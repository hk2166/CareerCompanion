#!/usr/bin/env python3
"""Package this local checkout. Credentials are excluded by default.

Pass --include-shared-keys only when intentionally giving the recipient readable
AI and contact-provider keys. Gmail and OAuth credentials are never exported.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import parse_env_text  # noqa: E402
from scripts.envfile import set_value  # noqa: E402

PREFIX = "CareerCompanion/"

# Only these are copied from your .env. An allowlist, so a key added to .env
# later never leaks into a shared copy by default. Apollo keys stay local
# even in shared-key builds as they may have broader account permissions.
SHARED_KEYS = (
    "LLM_ORDER",
    "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL",
    "OPENAI_API_KEY", "OPENAI_MODEL",
    "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL",
    "ENRICH_API_KEY", "PROSPEO_API_KEY",
)


def shared_env_text(own_env: Path, example: Path) -> tuple[str, list[str]]:
    """.env.example with SHARED_KEYS filled from own_env; returns (text, keys set)."""
    own = parse_env_text(own_env.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as d:
        env = Path(d) / ".env"
        env.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        done = []
        for key in SHARED_KEYS:
            if own.get(key):
                set_value(env, key, own[key])
                done.append(key)
        return env.read_text(encoding="utf-8"), done


def code_paths():
    """Use the working versions of tracked sources, including local fixes.
    Never follow symlinks or include private data directories."""
    listed = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode()
    # Explicit additions keep new local-only modules and their checks in a
    # package built before the first commit of this version.
    files = set(listed.split("\0")) | {
        "scripts/build_share_zip.py", "app/usage.py", "tests/test_pipeline_local.py",
        "tests/test_build_share_zip.py", "tests/test_delivery.py",
        "app/apollo.py", "tests/test_apollo.py", "app/providers.py", "app/hunter.py",
        "tests/test_providers.py", "tests/test_windows.py", "tests/test_source_health.py", "scripts/windows.py",
        "app/static/workspace.css", "app/static/workspace.js", "app/static/mark.svg",
        "app/static/anime.min.js", "app/static/anime-LICENSE.md",
        "scraper/sources/career_feeds.py", "tests/test_senders.py", "tests/test_scheduled_search.py",
    }
    attrs = subprocess.check_output(
        ["git", "check-attr", "-z", "export-ignore", "--stdin"],
        input=listed.encode(), cwd=ROOT).decode().split("\0")
    ignored = {attrs[i] for i in range(0, len(attrs) - 2, 3) if attrs[i + 2] == "set"}
    roots = {".env.example", ".gitignore", ".gitattributes", "README.md", "SETUP.md",
             "requirements.txt", "jobscan.py", "setup.sh", "start.sh", "starter/ats_companies.csv"}
    roots.update({"LICENSE", "setup.cmd", "start.cmd", "docs/overview.svg", "docs/launch.md",
                  ".github/workflows/tests.yml", "promo/index.jsx", "promo/Launch.jsx",
                  "promo/package.json", "promo/package-lock.json"})
    for name in sorted((files | roots) - ignored):
        path = ROOT / name
        if not path.is_file() or path.resolve() != path:
            continue
        if name in roots or name.startswith(("app/", "scraper/", "scripts/", "tests/")):
            private = path.name.startswith((".env", "client_secret", "token.json"))
            if (name != ".env.example" and private) or name.lower().endswith(".pdf"):
                continue
            yield name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--output", default=str(ROOT.parent / "CareerCompanion-share.zip"))
    ap.add_argument("--include-shared-keys", action="store_true",
                    help="Include readable AI and contact-provider keys, billed to you.")
    args = ap.parse_args(argv)
    out = Path(args.output).resolve()
    if (ROOT in out.parents and out.parent != ROOT / "dist") or out.suffix.lower() != ".zip":
        sys.exit("Choose a .zip in dist/ or outside the repository.")
    env_text = None
    if args.include_shared_keys:
        if out.parent == ROOT / "dist":
            sys.exit("The release directory is for code-only packages.")
        if not (ROOT / ".env").exists():
            sys.exit("No .env here to take keys from.")
        env_text, keys = shared_env_text(ROOT / ".env", ROOT / ".env.example")
        if not {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"}.intersection(keys):
            sys.exit("No AI key to share.")
    example = parse_env_text((ROOT / ".env.example").read_text(encoding="utf-8"))
    if any(value and key.endswith(("_KEY", "_PASSWORD", "_TOKEN", "_SECRET", "_EMAIL"))
           for key, value in example.items()):
        sys.exit("Remove credentials from .env.example before packaging.")
    names = list(code_paths())
    if not {"app/main.py", "app/apollo.py", "app/usage.py", "start.sh", ".env.example"}.issubset(names):
        sys.exit("Missing required source files.")
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as tmp:
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
                for name in names:
                    info = zipfile.ZipInfo.from_file(ROOT / name, PREFIX + name)
                    info.create_system = 3
                    info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
                    dst.writestr(info, (ROOT / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
                if env_text is not None:
                    info = zipfile.ZipInfo(PREFIX + ".env")
                    info.external_attr = 0o100600 << 16
                    dst.writestr(info, env_text)
            tmp.close()
            os.replace(tmp.name, out)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    print(f"Built {out}")
    if env_text is not None:
        print("Contains readable provider keys. Usage is billed to you.")
    else:
        print("Code only. Run setup.sh or setup.cmd with your own keys.")


if __name__ == "__main__":
    main()
