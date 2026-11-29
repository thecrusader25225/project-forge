
"""Persistent Idea Bank built from qualified signal evidence."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from forge.models import Signal, Idea, IdeaSignal


STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "are",
    "you", "your", "can", "could", "would", "should", "does",
    "not", "but", "have", "has", "was", "were", "into", "using",
    "use", "how", "when", "where", "which", "their", "they",
    "there", "then", "than", "while", "because",
}


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9_-]{2,}", (text or "").lower())
    return {word for word in words if word not in STOP_WORDS}


def similarity(a: str, b: str) -> float:
    left = tokens(a)
    right = tokens(b)

    if not left or not right:
        return 0.0

    return len(left & right) / len(left | right)


def make_fingerprint(category: str, statement: str) -> str:
    normalized = " ".join(sorted(tokens(statement)))
    raw = f"{category.lower()}|{normalized}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _confidence_from_evidence(count: int) -> str:
    if count >= 5:
        return "medium"
    if count >= 2:
        return "low_to_medium"
    return "low"


def _find_matching_idea(
    db: Session,
    category: str,
    statement: str,
    threshold: float = 0.48,
) -> Idea | None:
    """Find a lexical match within the same category.

    This is intentionally conservative. Semantic adjudication will be
    added to the Product Manager workflow rather than blindly merging ideas.
    """
    candidates = db.scalars(
        select(Idea).where(
            Idea.category == category,
            Idea.status == "active",
        )
    ).all()

    best = None
    best_score = 0.0

    for candidate in candidates:
        score = similarity(statement, candidate.statement)

        if score > best_score:
            best = candidate
            best_score = score

    if best is not None and best_score >= threshold:
        return best

    return None


def sync_idea_bank(
    db: Session,
    limit: int = 1000,
    progress=None,
) -> dict:
    """Create or update ideas from qualified signals.

    Raw signals and their analyses are never modified.
    """
    signals = db.scalars(
        select(Signal)
        .where(Signal.analysis_status == "analyzed")
        .order_by(Signal.id)
    ).all()

    qualified = [
        signal for signal in signals
        if (
            isinstance(signal.analysis, dict)
            and signal.analysis.get("qualification_version") == 1
            and signal.analysis.get(
                "is_product_opportunity_candidate"
            ) is True
            and len(
                (signal.analysis.get("problem_statement") or "").strip()
            ) >= 20
        )
    ][:limit]

    created = 0
    linked = 0
    already_linked = 0

    for index, signal in enumerate(qualified, start=1):
        analysis = signal.analysis or {}
        statement = analysis["problem_statement"].strip()
        category = analysis.get("category") or "Other"

        existing_link = db.scalar(
            select(IdeaSignal).where(
                IdeaSignal.signal_id == signal.id
            )
        )

        if existing_link is not None:
            already_linked += 1
            continue

        fingerprint = make_fingerprint(category, statement)

        idea = db.scalar(
            select(Idea).where(Idea.fingerprint == fingerprint)
        )

        if idea is None:
            idea = _find_matching_idea(
                db,
                category,
                statement,
            )

        if idea is None:
            idea = Idea(
                fingerprint=fingerprint,
                statement=statement[:5000],
                job_to_be_done="",
                affected_users=[
                    analysis.get("target_user")
                    or analysis.get("affected_user")
                    or "Unknown"
                ],
                category=category,
                impact=analysis.get("pain_level", "unknown"),
                frequency="unknown",
                confidence="low",
                evidence_count=0,
                status="active",
            )
            db.add(idea)
            db.flush()
            created += 1

        contribution = (
            f"Original signal: {signal.title}\n"
            f"Source: {signal.source.kind}\n"
            f"URL: {signal.url}"
        )

        db.add(
            IdeaSignal(
                idea_id=idea.id,
                signal_id=signal.id,
                contribution=contribution,
            )
        )

        idea.evidence_count = (
            db.scalar(
                select(func.count(IdeaSignal.id)).where(
                    IdeaSignal.idea_id == idea.id
                )
            ) or 0
        ) + 1

        idea.confidence = _confidence_from_evidence(
            idea.evidence_count
        )
        idea.updated_at = datetime.now(timezone.utc)

        linked += 1

        if index % 25 == 0:
            db.commit()

        if progress:
            progress(index, len(qualified))

    db.commit()

    return {
        "qualified_signals": len(qualified),
        "ideas_created": created,
        "evidence_links_created": linked,
        "already_linked": already_linked,
        "total_ideas": db.scalar(
            select(func.count(Idea.id))
        ) or 0,
    }


def idea_report(db: Session, limit: int = 50) -> list[dict]:
    """Return ideas with their supporting signal evidence."""
    rows = db.scalars(
        select(Idea)
        .order_by(
            Idea.evidence_count.desc(),
            Idea.updated_at.desc(),
        )
        .limit(limit)
    ).all()

    output = []

    for idea in rows:
        signals = db.scalars(
            select(Signal)
            .join(IdeaSignal, IdeaSignal.signal_id == Signal.id)
            .where(IdeaSignal.idea_id == idea.id)
            .order_by(Signal.id)
        ).all()

        output.append({
            "id": idea.id,
            "statement": idea.statement,
            "category": idea.category,
            "evidence_count": idea.evidence_count,
            "confidence": idea.confidence,
            "affected_users": idea.affected_users,
            "sources": sorted({
                signal.source.kind for signal in signals
            }),
            "signals": [
                {
                    "id": signal.id,
                    "title": signal.title,
                    "url": signal.url,
                }
                for signal in signals
            ],
        })

    return output
