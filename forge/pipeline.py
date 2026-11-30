
from forge.analysis import OllamaAnalyzer
from forge.collection_engine import collect_pages
from forge.db import SessionLocal
from forge.opportunities import analyze_pending


def collect_all(target: int | None = None) -> dict:
    return collect_pages(target=target)


def analyze_all(limit: int = 100, progress=None) -> dict:
    db = SessionLocal()
    try:
        return analyze_pending(
            db,
            OllamaAnalyzer(),
            limit=limit,
            progress=progress,
        )
    finally:
        db.close()


def run_once(progress=None) -> dict:
    collection = collect_all()
    analysis = analyze_all(progress=progress)
    return {
        "collection": collection,
        "analysis": analysis,
    }
