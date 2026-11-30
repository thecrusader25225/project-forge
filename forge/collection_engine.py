
from datetime import datetime, timezone

from sqlalchemy import select

from forge.collectors.common import content_hash
from forge.db import SessionLocal
from forge.models import (
    CollectionCheckpoint,
    CollectionRun,
    CollectionTask,
    Signal,
    Source,
)


def _now():
    return datetime.now(timezone.utc)


def _get_checkpoint(db, source_kind: str, task_key: str):
    return db.scalar(
        select(CollectionCheckpoint).where(
            CollectionCheckpoint.source_kind == source_kind,
            CollectionCheckpoint.task_key == task_key,
        )
    )


def _get_task(db, run_id: int, source_kind: str, task_key: str, query: str):
    task = db.scalar(
        select(CollectionTask).where(
            CollectionTask.run_id == run_id,
            CollectionTask.task_key == f"{source_kind}:{task_key}",
        )
    )

    if task is None:
        task = CollectionTask(
            run_id=run_id,
            source_kind=source_kind,
            task_key=f"{source_kind}:{task_key}",
            query=query,
            status="running",
            started_at=_now(),
        )
        db.add(task)
        db.flush()

    return task


def _get_source(db, item):
    source = db.scalar(
        select(Source).where(
            Source.kind == item.source_kind,
            Source.name == item.source_name,
            Source.url == item.source_url,
        )
    )

    if source is None:
        source = Source(
            kind=item.source_kind,
            name=item.source_name,
            url=item.source_url,
            enabled=True,
        )
        db.add(source)
        db.flush()

    return source


def _persist_page(
    db,
    run_id: int,
    collector_kind: str,
    page,
):
    task = _get_task(
        db,
        run_id,
        collector_kind,
        page.task_key,
        page.query,
    )

    checkpoint = _get_checkpoint(
        db,
        collector_kind,
        page.task_key,
    )

    if checkpoint is None:
        checkpoint = CollectionCheckpoint(
            source_kind=collector_kind,
            task_key=page.task_key,
            cursor={},
        )
        db.add(checkpoint)
        db.flush()

    page_new = 0
    page_duplicate = 0

    for item in page.items:
        task.signals_found += 1

        source = _get_source(db, item)
        digest = content_hash(item.title, item.body, item.url)

        exists = db.scalar(
            select(Signal.id).where(Signal.content_hash == digest)
        )

        if exists is not None:
            page_duplicate += 1
            continue

        # The external ID constraint is source-specific. Check it too,
        # because some sources can return the same item under changed text.
        same_external_id = db.scalar(
            select(Signal.id).where(
                Signal.source_id == source.id,
                Signal.external_id == item.external_id,
            )
        )

        if same_external_id is not None:
            page_duplicate += 1
            continue

        db.add(Signal(
            source_id=source.id,
            external_id=item.external_id,
            content_hash=digest,
            title=item.title[:2000],
            body=item.body[:12000],
            url=item.url,
            author=item.author,
            published_at=item.published_at,
            raw_metadata=item.raw_metadata,
        ))
        page_new += 1
        source.last_collected_at = _now()

    task.pages_fetched += 1
    task.signals_new += page_new
    task.signals_duplicate += page_duplicate

    checkpoint.cursor = page.next_cursor
    checkpoint.pages_fetched += 1
    checkpoint.items_seen += len(page.items)
    checkpoint.items_new += page_new
    checkpoint.backfill_complete = not page.has_more
    checkpoint.last_successful_at = _now()

    if not page.has_more:
        task.status = "completed"
        task.finished_at = _now()
    else:
        task.status = "running"

    # Signals and checkpoint advance together.
    db.commit()

    return {
        "found": len(page.items),
        "new": page_new,
        "duplicate": page_duplicate,
    }


def collect_pages(target: int | None = None) -> dict:
    from forge.collectors import (
        GitHubCollector,
        HackerNewsCollector,
        RSSCollector,
    )
    from forge.sources import load_sources

    collectors = {
        "github": GitHubCollector(),
        "hackernews": HackerNewsCollector(),
        "rss": RSSCollector(),
    }

    config = load_sources()
    db = SessionLocal()

    run = CollectionRun(status="running")
    db.add(run)
    db.commit()

    totals = {
        "run_id": run.id,
        "target": target,
        "found": 0,
        "new": 0,
        "duplicate": 0,
        "pages": 0,
        "errors": {},
    }

    try:
        for kind, collector in collectors.items():
            section = config.get(kind, {})
            if not section.get("enabled", False):
                continue

            if target is not None and totals["new"] >= target:
                break

            try:
                checkpoints = {}
                rows = db.scalars(
                    select(CollectionCheckpoint).where(
                        CollectionCheckpoint.source_kind == kind
                    )
                ).all()

                for row in rows:
                    checkpoints[row.task_key] = row.cursor or {}

                for page in collector.iter_pages(section, checkpoints):
                    if target is not None and totals["new"] >= target:
                        break

                    result = _persist_page(
                        db,
                        run.id,
                        kind,
                        page,
                    )

                    totals["found"] += result["found"]
                    totals["new"] += result["new"]
                    totals["duplicate"] += result["duplicate"]
                    totals["pages"] += 1

                    run.signals_found = totals["found"]
                    run.signals_new = totals["new"]
                    db.commit()

            except Exception as exc:
                db.rollback()
                totals["errors"][kind] = str(exc)[:1000]

                # Mark already-created tasks for this collector as failed.
                tasks = db.scalars(
                    select(CollectionTask).where(
                        CollectionTask.run_id == run.id,
                        CollectionTask.source_kind == kind,
                        CollectionTask.status == "running",
                    )
                ).all()

                for task in tasks:
                    task.status = "failed"
                    task.error = str(exc)[:2000]
                    task.finished_at = _now()

                db.commit()

        run.signals_found = totals["found"]
        run.signals_new = totals["new"]
        run.errors = totals["errors"]
        run.status = (
            "completed_with_errors"
            if totals["errors"]
            else "completed"
        )
        run.finished_at = _now()
        db.commit()

        return totals

    except Exception:
        db.rollback()
        run.status = "failed"
        run.finished_at = _now()
        db.commit()
        raise

    finally:
        db.close()
