import hashlib
import re
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select, delete
from sqlalchemy.orm import Session

from forge.models import (
    Signal,
    Opportunity,
    OpportunitySignal,
)

def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9_-]{2,}", (text or "").lower())
    stop = {"the", "and", "for", "with", "from", "that", "this", "are", "you",
            "your", "can", "could", "would", "should", "does", "not", "but",
            "have", "has", "was", "were", "into", "using", "use", "how"}
    return {w for w in words if w not in stop}


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def fingerprint(category: str, title: str) -> str:
    raw = f"{category.lower()}|{' '.join(sorted(tokens(title)))}"
    return hashlib.sha256(raw.encode()).hexdigest()


def calculate_score(signal_count: int, source_count: int, pain_levels: list[str],
                    evidence_levels: list[str]) -> float:
    # A transparent heuristic, not a market-size estimate.
    pain = {"low": 0.2, "medium": 0.6, "high": 1.0}
    evidence = {"low": 0.2, "medium": 0.6, "high": 1.0}
    repetition = min(signal_count / 5, 1.0) * 35
    diversity = min(source_count / 3, 1.0) * 25
    pain_score = (sum(pain.get(x, 0.3) for x in pain_levels) /
                  max(len(pain_levels), 1)) * 20
    evidence_score = (sum(evidence.get(x, 0.3) for x in evidence_levels) /
                      max(len(evidence_levels), 1)) * 20
    return round(min(100.0, repetition + diversity + pain_score + evidence_score), 1)


def link_signal_to_opportunity(db: Session, signal: Signal, analysis: dict):
    if not analysis.get("is_actionable"):
        return None

    category = analysis.get("category", "Other")
    title = analysis.get("opportunity_title") or signal.title
    problem = analysis.get("problem_statement") or signal.title
    target = analysis.get("target_user") or "Not established"

    candidates = db.scalars(
        select(Opportunity).where(Opportunity.category == category)
    ).all()

    best, best_score = None, 0.0
    comparison = f"{title} {problem}"
    for candidate in candidates:
        candidate_text = f"{candidate.title} {candidate.problem_statement}"
        score = similarity(comparison, candidate_text)
        if score > best_score:
            best, best_score = candidate, score

    # Conservative lexical grouping. LLM-based cluster adjudication can be added later.
    if best is not None and best_score >= 0.22:
        opportunity = best
    else:
        fp = fingerprint(category, title)
        opportunity = db.scalar(select(Opportunity).where(Opportunity.fingerprint == fp))
        if opportunity is None:
            opportunity = Opportunity(
                fingerprint=fp,
                title=title[:300],
                problem_statement=problem[:5000],
                proposed_solution=(analysis.get("proposed_solution") or "")[:5000],
                target_user=target[:300],
                category=category,
                status="discovered",
                evidence_summary="Initial evidence; not yet independently validated.",
            )
            db.add(opportunity)
            db.flush()

    exists = db.scalar(select(OpportunitySignal).where(
        OpportunitySignal.opportunity_id == opportunity.id,
        OpportunitySignal.signal_id == signal.id
    ))
    if exists is None:
        db.add(OpportunitySignal(opportunity_id=opportunity.id, signal_id=signal.id))
        db.flush()

    linked = db.scalars(
        select(Signal).join(OpportunitySignal).where(
            OpportunitySignal.opportunity_id == opportunity.id
        )
    ).all()
    sources = {x.source.kind for x in linked}
    analyses = [x.analysis or {} for x in linked]
    opportunity.signal_count = len(linked)
    opportunity.source_count = len(sources)
    opportunity.last_seen_at = datetime.now(timezone.utc)
    opportunity.score = calculate_score(
        len(linked), len(sources),
        [x.get("pain_level", "unknown") for x in analyses],
        [x.get("evidence_strength", "low") for x in analyses],
    )
    return opportunity


def _signal_terms(signal: Signal) -> set[str]:
    return tokens(f"{signal.title} {signal.body[:1200]}")


def _make_batches(signals: list[Signal], batch_size: int = 8) -> list[list[Signal]]:
    """Greedy lexical grouping, then pack remaining items; no extra LLM calls."""
    remaining = list(signals)
    batches: list[list[Signal]] = []
    while remaining:
        seed = remaining.pop(0)
        group = [seed]
        seed_terms = _signal_terms(seed)
        ranked = sorted(
            ((len(seed_terms & _signal_terms(item)) / max(len(seed_terms | _signal_terms(item)), 1), item)
             for item in remaining), key=lambda pair: pair[0], reverse=True
        )
        selected = [item for score, item in ranked if score >= 0.10][:batch_size - 1]
        selected_ids = {item.id for item in selected}
        group.extend(selected)
        remaining = [item for item in remaining if item.id not in selected_ids]
        # Fill under-sized groups so singleton-heavy datasets still use batched inference.
        while len(group) < batch_size and remaining:
            group.append(remaining.pop(0))
        batches.append(group)
    return batches


def analyze_pending(db: Session, analyzer, limit: int = 100, progress=None) -> dict:
    """
    Qualify pending signals and reprocess signals from older qualification versions.

    Old opportunity links are removed before requalification. Qualified signals
    are linked again; rejected signals remain in the database without links.
    """
    all_signals = db.scalars(
        select(Signal).order_by(Signal.collected_at.desc())
    ).all()

    pending = [
    signal
    for signal in all_signals
    if (
        signal.analysis_status == "pending"
        or not isinstance(signal.analysis, dict)
        or signal.analysis.get("qualification_version") != 1
        or signal.analysis.get("analysis_mode") == "heuristic_fallback"
        or bool(signal.analysis.get("analysis_error"))
    )
][:limit]

    batches = _make_batches(pending, batch_size=2)

    qualified = 0
    completed = 0
    failures = 0

    for batch_index, batch in enumerate(batches, start=1):
        results = analyzer.analyze_batch(batch)

        for signal in batch:
            analysis = results.get(signal.id) or {
                "is_actionable": False,
                "is_product_opportunity_candidate": False,
                "classification": "irrelevant",
                "qualification_version": 1,
                "analysis_mode": "failed_fallback",
                "analysis_error": "No analysis result returned",
                "rejection_reason": "No valid analysis was returned.",
            }

            # Remove links from the previous analysis before applying the new one.
            db.execute(
                delete(OpportunitySignal).where(
                    OpportunitySignal.signal_id == signal.id
                )
            )

            analysis.setdefault("qualification_version", 1)
            analysis.setdefault(
                "is_product_opportunity_candidate",
                bool(analysis.get("is_actionable")),
            )
            analysis.setdefault("is_actionable", False)

            signal.analysis = analysis
            signal.analysis_status = "analyzed"

            if analysis.get("analysis_error"):
                failures += 1

            if analysis.get("is_product_opportunity_candidate"):
                link_signal_to_opportunity(db, signal, analysis)
                qualified += 1

            completed += 1

        # Preserve progress if a later batch fails or the process is interrupted.
        db.commit()

        if progress:
            progress(completed, len(pending), batch_index, len(batches))

    # Remove opportunities that no longer have any qualified evidence.
    opportunities = db.scalars(select(Opportunity)).all()

    for opportunity in opportunities:
        linked = db.scalars(
            select(Signal)
            .join(OpportunitySignal)
            .where(OpportunitySignal.opportunity_id == opportunity.id)
        ).all()

        if not linked:
            db.delete(opportunity)
            continue

        analyses = [signal.analysis or {} for signal in linked]
        source_kinds = {signal.source.kind for signal in linked}

        opportunity.signal_count = len(linked)
        opportunity.source_count = len(source_kinds)
        opportunity.last_seen_at = datetime.now(timezone.utc)

        opportunity.score = calculate_score(
            len(linked),
            len(source_kinds),
            [item.get("pain_level", "unknown") for item in analyses],
            [item.get("evidence_strength", "low") for item in analyses],
        )

    db.commit()

    return {
        "analyzed": completed,
        "qualified": qualified,
        "actionable": qualified,
        "batches": len(batches),
        "fallback_or_errors": failures,
        "remaining_outdated": sum(
            1
            for signal in all_signals
            if signal.analysis_status == "pending"
            or not isinstance(signal.analysis, dict)
            or signal.analysis.get("qualification_version") != 1
        ),
    }


