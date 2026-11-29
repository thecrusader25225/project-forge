from forge.opportunities import similarity, fingerprint, calculate_score


def test_similarity_identical():
    assert similarity("offline JSON visual diff tool", "offline JSON visual diff tool") == 1.0


def test_similarity_unrelated():
    assert similarity("drone optical flow landing", "recipe meal planner grocery") < 0.1


def test_fingerprint_stable():
    assert fingerprint("Developer Tools", "Visual JSON Diff") == fingerprint(
        "Developer Tools", "JSON Visual Diff"
    )


def test_score_bounded():
    score = calculate_score(100, 100, ["high"], ["high"])
    assert 0 <= score <= 100


def test_make_batches_respects_batch_limit():
    from types import SimpleNamespace
    from forge.opportunities import _make_batches

    signals = [SimpleNamespace(id=i, title=f"CSV import freezes {i}",
                               body="Large CSV files cause application performance problems")
               for i in range(1, 19)]
    batches = _make_batches(signals, batch_size=8)
    assert [len(batch) for batch in batches] == [8, 8, 2]
    assert len({item.id for batch in batches for item in batch}) == 18


def test_analyze_pending_commits_each_batch():
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from forge.db import Base
    from forge.models import Source, Signal
    from forge.opportunities import analyze_pending

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    class FakeAnalyzer:
        def __init__(self):
            self.calls = 0
        def analyze_batch(self, batch):
            self.calls += 1
            return {s.id: {"is_actionable": False, "analysis_mode": "test"} for s in batch}

    with Session() as db:
        source = Source(kind="github", name="test", url="https://example.com")
        db.add(source)
        db.flush()
        for i in range(17):
            db.add(Signal(source_id=source.id, external_id=str(i), content_hash=f"{i:064x}",
                          title=f"Issue {i}", body="A sufficiently long issue description",
                          url=f"https://example.com/{i}", analysis_status="pending"))
        db.commit()
        analyzer = FakeAnalyzer()
        result = analyze_pending(db, analyzer, limit=100)
        assert result["analyzed"] == 17
        assert result["batches"] == 3
        assert analyzer.calls == 3
        assert db.scalar(select(Signal).where(Signal.analysis_status == "pending")) is None
    engine.dispose()
