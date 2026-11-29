from datetime import datetime, timezone
from sqlalchemy import select
from forge.db import SessionLocal
from forge.models import Source, Signal, CollectionRun
from forge.collectors import GitHubCollector, HackerNewsCollector, RSSCollector
from forge.collectors.common import content_hash
from forge.sources import load_sources
from forge.analysis import OllamaAnalyzer
from forge.opportunities import analyze_pending


COLLECTORS = {
    "github": GitHubCollector(),
    "hackernews": HackerNewsCollector(),
    "rss": RSSCollector(),
}


def collect_all() -> dict:
    config = load_sources()
    db = SessionLocal()
    run = CollectionRun(status="running")
    db.add(run)
    db.commit()
    errors = {}
    found = new = 0
    try:
        for kind, collector in COLLECTORS.items():
            section = config.get(kind, {})
            if not section.get("enabled", False):
                continue
            try:
                items = collector.collect(section)
                found += len(items)
                for item in items:
                    source = db.scalar(select(Source).where(
                        Source.kind == item.source_kind,
                        Source.name == item.source_name,
                        Source.url == item.source_url,
                    ))
                    if source is None:
                        source = Source(
                            kind=item.source_kind, name=item.source_name,
                            url=item.source_url, enabled=True
                        )
                        db.add(source)
                        db.flush()
                    digest = content_hash(item.title, item.body, item.url)
                    exists = db.scalar(select(Signal).where(
                        Signal.content_hash == digest
                    ))
                    if exists is None:
                        signal = Signal(
                            source_id=source.id,
                            external_id=item.external_id,
                            content_hash=digest,
                            title=item.title[:2000],
                            body=item.body[:12000],
                            url=item.url,
                            author=item.author,
                            published_at=item.published_at,
                            raw_metadata=item.raw_metadata,
                        )
                        db.add(signal)
                        new += 1
                    source.last_collected_at = datetime.now(timezone.utc)
                db.commit()
            except Exception as exc:
                db.rollback()
                errors[kind] = str(exc)[:1000]
        run.signals_found = found
        run.signals_new = new
        run.errors = errors
        run.status = "completed" if not errors else "completed_with_errors"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        raise
    finally:
        db.close()
    return {"run_id": run.id, "found": found, "new": new, "errors": errors}


def analyze_all(limit: int = 100, progress=None) -> dict:
    db = SessionLocal()
    try:
        return analyze_pending(db, OllamaAnalyzer(), limit=limit, progress=progress)
    finally:
        db.close()


def run_once(progress=None) -> dict:
    collection = collect_all()
    analysis = analyze_all(progress=progress)
    return {"collection": collection, "analysis": analysis}
