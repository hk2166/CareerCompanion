from app.config import parse_env_text
from scripts.build_share_zip import shared_env_text


def test_only_allowlisted_keys_are_shared(tmp_path):
    own = tmp_path / "own.env"
    own.write_text(
        "ANTHROPIC_API_KEY=sk-ant-x\nDEEPSEEK_API_KEY=sk-d\nENRICH_API_KEY=e1\n"
        "SENDER_EMAIL=me@example.com\nGMAIL_APP_PASSWORD=abcd\n"
        "SUPABASE_URL=https://r.supabase.co\nSUPABASE_SECRET_KEY=sb_secret_x\n"
        "GOOGLE_REFRESH_TOKEN=tok\nSOME_NEW_SECRET=zzz\n"
    )
    example = tmp_path / ".env.example"
    example.write_text("ANTHROPIC_API_KEY=\nSENDER_EMAIL=\nGMAIL_APP_PASSWORD=\nSUPABASE_URL=\n")

    text, keys = shared_env_text(own, example)
    env = parse_env_text(text)

    assert env["ANTHROPIC_API_KEY"] == "sk-ant-x"
    assert env["DEEPSEEK_API_KEY"] == "sk-d"
    assert env["ENRICH_API_KEY"] == "e1"
    for leaked in ("me@example.com", "abcd", "supabase", "sb_secret", "tok", "zzz"):
        assert leaked not in text
    assert set(keys) == {"ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "ENRICH_API_KEY"}


def test_code_only_package_uses_local_app_and_excludes_private_data(tmp_path):
    import zipfile
    import pytest
    from scripts import build_share_zip as builder
    if not (builder.ROOT / ".git").exists():
        pytest.skip("requires a repository checkout")
    target = tmp_path / "fixture.zip"
    builder.main(["-o", str(target)])
    with zipfile.ZipFile(target) as z:
        paths = {name.removeprefix(builder.PREFIX) for name in z.namelist()}
        assert {"app/main.py", ".env.example", "setup.sh", "start.sh"} <= paths
        assert not paths.intersection({".env", "render.yaml", "app/store_supabase.py"})
        assert not any(name.startswith(("profile/", "clientscout/", "data/")) for name in paths)
        assert z.read(builder.PREFIX + "app/main.py") == (builder.ROOT / "app/main.py").read_bytes()
        assert z.getinfo(builder.PREFIX + "start.sh").external_attr >> 16 & 0o100
