from app import starter, store


def _write(path, rows):
    path.write_text("company_name,platform,slug\n" + "".join(
        f"{n},{p},{s}\n" for n, p, s in rows))


def test_seeds_when_empty(tmp_path, monkeypatch):
    f = tmp_path / "s.csv"
    _write(f, [("A", "greenhouse", "a"), ("B", "lever", "b"), ("C", "ashby", "c")])
    monkeypatch.setattr(starter, "STARTER_FILE", f)
    assert starter.seed_ats_companies_if_empty() == 3
    assert len(store.get_ats_companies()) == 3
    assert starter.seed_ats_companies_if_empty() == 0


def test_skips_when_boards_exist(tmp_path, monkeypatch):
    f = tmp_path / "s.csv"
    _write(f, [("A", "greenhouse", "a")])
    monkeypatch.setattr(starter, "STARTER_FILE", f)
    store.upsert_ats_companies([{"company_name": "X", "platform": "lever", "slug": "x"}])
    assert starter.seed_ats_companies_if_empty() == 0
    assert store.get_ats_companies() == [("lever", "x")]


def test_missing_file_seeds_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(starter, "STARTER_FILE", tmp_path / "nope.csv")
    assert starter.seed_ats_companies_if_empty() == 0


def test_header_only_seeds_nothing(tmp_path, monkeypatch):
    f = tmp_path / "s.csv"
    _write(f, [])
    monkeypatch.setattr(starter, "STARTER_FILE", f)
    assert starter.seed_ats_companies_if_empty() == 0


def test_pipeline_seeds_before_fetch(monkeypatch):
    from app import pipeline
    order = []
    monkeypatch.setattr(starter, "seed_ats_companies_if_empty",
                        lambda log=None: order.append("seed") or 0)
    monkeypatch.setattr(pipeline, "fetch_all",
                        lambda ats, log=None, **kwargs: order.append("fetch") or [])
    pipeline.run_pipeline(do_enrich=False, do_draft=False, log=lambda m: None)
    assert order == ["seed", "fetch"]


def test_pipeline_survives_seed_failure(monkeypatch):
    from app import pipeline
    logs = []

    def boom(log=None):
        raise RuntimeError("disk full")
    monkeypatch.setattr(starter, "seed_ats_companies_if_empty", boom)
    monkeypatch.setattr(pipeline, "fetch_all", lambda ats, log=None, **kwargs: [])
    pipeline.run_pipeline(do_enrich=False, do_draft=False, log=logs.append)
    assert any("disk full" in m for m in logs)
    assert any("Total postings fetched" in m for m in logs)
