
"""Product Manager agent for Project Forge.

The agent synthesizes persistent problem ideas into distinct product concepts,
persists every generated concept, and selects a non-overlapping portfolio.

It does not perform competitor research or claim market validation.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

import httpx
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from forge.config import get_settings
from forge.models import (
    Idea,
    IdeaSignal,
    Signal,
    ProductConcept,
    ConceptIdea,
    ConceptRelationship,
    PortfolioCycle,
    PortfolioSelection,
)


PRODUCT_MANAGER_PROMPT = """
You are Project Forge's Product Manager.

You receive an Idea Bank containing normalized software problems collected
from real-world sources.

Your responsibility is to develop a curated portfolio of independent
software product hypotheses from these ideas.

You are NOT a summarization engine. You must reason about users, jobs to be
done, product boundaries, product independence, and portfolio overlap.

CORE PRINCIPLES

1. A software bug is not automatically a product opportunity.
2. A feature request is not automatically a standalone product.
3. A product must deliver a coherent, repeatable user outcome.
4. Prefer combining multiple complementary ideas when they reveal a
   broader underlying user need.
5. Do not combine unrelated problems merely because they share keywords
   or a technical category.
6. A product must have a clear target user and a coherent purpose.
7. Do not turn every idea into a product.
8. Do not invent market demand, competitors, customers, revenue, or
   differentiation evidence.
9. Differentiation must be labelled as a hypothesis when it has not
   been researched.
10. A single idea may justify a product hypothesis only when it describes
    a sufficiently broad, independently addressable user need. Mark its
    evidence strength accordingly.
11. Prefer a smaller number of coherent concepts over many weak concepts.

PRODUCT TAXONOMY

Choose exactly one product_type:

- standalone_application
- developer_utility
- workflow_automation
- plugin_extension
- infrastructure_component
- desktop_software
- library_or_sdk
- other

PRODUCT THINKING

For each concept, reason about:

- The actual user.
- The user's job to be done.
- The problem being solved.
- Why the solution should exist independently.
- Its core capabilities.
- The value delivered to the user.
- Technical feasibility.
- What remains unknown.

PORTFOLIO DIVERSITY

Concepts must solve meaningfully different user problems.

Do not generate:
- Multiple versions of the same application.
- A standalone product and a thin utility wrapper around it.
- Separate concepts that differ only in implementation technology.
- Several concepts that are merely features of one coherent product.

Prefer concepts with distinct primary user needs.

IDEA ATTRIBUTION

Every concept MUST cite one or more valid idea IDs from the supplied Idea Bank.

Use:
- primary_idea_ids: ideas that define the product's central problem.
- supporting_idea_ids: ideas that provide additional context or capabilities.

Never invent IDs.

A primary idea must not be assigned to multiple concepts in the same
portfolio unless there is an exceptionally clear reason. Prefer unique
primary idea assignments.

EXISTING PORTFOLIO

Avoid proposing products that duplicate existing concepts.

If an existing concept already addresses the same user job, do not
repackage it under a different name.

OUTPUT

Return ONLY valid JSON in this shape:

{
  "summary": "Short explanation of the portfolio strategy",
  "concepts": [
    {
      "title": "Product name",
      "description": "What the product does and for whom",
      "primary_idea_ids": [1, 2],
      "supporting_idea_ids": [3],
      "target_users": ["Specific user group"],
      "user_value": "The concrete outcome delivered",
      "product_type": "standalone_application",
      "differentiation_hypothesis": "An unvalidated hypothesis, or unknown",
      "core_capabilities": [
        "Capability one",
        "Capability two"
      ],
      "feasibility": "medium",
      "evidence_strength": "low",
      "reasoning": "Why these ideas form one coherent product",
      "missing_evidence": [
        "What needs further investigation"
      ]
    }
  ]
}

The concepts array MUST be ordered from strongest to weakest candidate.

Generate at most 8 concepts.

It is acceptable to return an empty concepts array if no coherent
product opportunity can be formulated.

Use only these values:
feasibility: low, medium, high, unknown
evidence_strength: low, medium, high

Do not assign numerical market scores.
Do not claim that a product is validated.
"""


def _utcnow():
    return datetime.now(timezone.utc)


def _fingerprint(title: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return hashlib.sha256(normalized.encode()).hexdigest()


def _clean_list(value, limit=12):
    if not isinstance(value, list):
        return []

    return [
        str(item).strip()[:500]
        for item in value[:limit]
        if isinstance(item, str) and item.strip()
    ]


def _load_ideas(db: Session, limit: int) -> list[dict]:
    ideas = db.scalars(
        select(Idea)
        .where(Idea.status == "active")
        .order_by(
            Idea.evidence_count.desc(),
            Idea.updated_at.desc(),
        )
        .limit(limit)
    ).all()

    result = []

    for idea in ideas:
        evidence = db.scalars(
            select(Signal)
            .join(
                IdeaSignal,
                IdeaSignal.signal_id == Signal.id,
            )
            .where(IdeaSignal.idea_id == idea.id)
            .order_by(Signal.id)
        ).all()

        result.append({
            "id": idea.id,
            "statement": idea.statement,
            "job_to_be_done": idea.job_to_be_done,
            "affected_users": idea.affected_users or [],
            "category": idea.category,
            "impact": idea.impact,
            "frequency": idea.frequency,
            "confidence": idea.confidence,
            "evidence_count": idea.evidence_count,
            "evidence": [
                {
                    "signal_id": signal.id,
                    "title": signal.title[:300],
                    "source": signal.source.kind,
                    "url": signal.url,
                }
                for signal in evidence
            ],
        })

    return result


def _load_existing_concepts(db: Session) -> list[dict]:
    concepts = db.scalars(
        select(ProductConcept)
        .where(ProductConcept.status != "rejected")
        .order_by(ProductConcept.updated_at.desc())
        .limit(50)
    ).all()

    return [
        {
            "title": concept.title,
            "description": concept.description[:1000],
            "target_users": concept.target_users or [],
            "status": concept.status,
        }
        for concept in concepts
    ]


def _call_model(ideas: list[dict], existing: list[dict]) -> dict:
    settings = get_settings()

    if not settings.ollama_enabled:
        raise RuntimeError(
            "Product Manager requires Ollama. "
            "Heuristic fallback is intentionally disabled."
        )

    prompt = {
        "ideas": ideas,
        "existing_portfolio": existing,
        "task": (
            "Synthesize the Idea Bank into a curated, non-overlapping "
            "portfolio of independent software product hypotheses."
        ),
    }

    timeout = max(settings.ollama_timeout_seconds, 900)

    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            f"{settings.ollama_base_url.rstrip('/')}/api/chat",
            json={
                "model": settings.ollama_model,
                "stream": False,
                "think": True,
                "format": "json",
                "messages": [
                    {
                        "role": "system",
                        "content": PRODUCT_MANAGER_PROMPT,
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            prompt,
                            ensure_ascii=False,
                        ),
                    },
                ],
                "options": {
                    "temperature": 0.2,
                    "num_predict": 5000,
                },
            },
        )

        response.raise_for_status()

        content = response.json()["message"]["content"]
        parsed = json.loads(content)

    if not isinstance(parsed, dict):
        raise ValueError("Product Manager returned invalid JSON structure")

    if not isinstance(parsed.get("concepts"), list):
        raise ValueError("Product Manager response has no concepts array")

    return parsed


def _validate_concept(raw: dict, valid_ids: set[int]) -> dict | None:
    if not isinstance(raw, dict):
        return None

    title = str(raw.get("title") or "").strip()
    description = str(raw.get("description") or "").strip()

    if len(title) < 4 or len(description) < 30:
        return None

    try:
        primary = list({
            int(value)
            for value in raw.get("primary_idea_ids", [])
            if int(value) in valid_ids
        })
        supporting = list({
            int(value)
            for value in raw.get("supporting_idea_ids", [])
            if int(value) in valid_ids
        })
    except (TypeError, ValueError):
        return None

    if not primary:
        return None

    # Primary ideas cannot also be supporting ideas.
    supporting = [
        idea_id for idea_id in supporting
        if idea_id not in primary
    ]

    product_types = {
        "standalone_application",
        "developer_utility",
        "workflow_automation",
        "plugin_extension",
        "infrastructure_component",
        "desktop_software",
        "library_or_sdk",
        "other",
    }

    feasibility_values = {"low", "medium", "high", "unknown"}
    evidence_values = {"low", "medium", "high"}

    product_type = raw.get("product_type", "other")
    feasibility = raw.get("feasibility", "unknown")
    evidence_strength = raw.get("evidence_strength", "low")

    if product_type not in product_types:
        product_type = "other"

    if feasibility not in feasibility_values:
        feasibility = "unknown"

    if evidence_strength not in evidence_values:
        evidence_strength = "low"

    return {
        "title": title[:300],
        "description": description[:10000],
        "primary_idea_ids": primary,
        "supporting_idea_ids": supporting,
        "target_users": _clean_list(raw.get("target_users")),
        "user_value": str(raw.get("user_value") or "")[:3000],
        "product_type": product_type,
        "differentiation_hypothesis": str(
            raw.get("differentiation_hypothesis") or "Unknown"
        )[:3000],
        "core_capabilities": _clean_list(
            raw.get("core_capabilities")
        ),
        "feasibility": feasibility,
        "evidence_strength": evidence_strength,
        "reasoning": str(raw.get("reasoning") or "")[:5000],
        "missing_evidence": _clean_list(
            raw.get("missing_evidence")
        ),
    }


def _save_concept(db: Session, data: dict) -> ProductConcept:
    fingerprint = _fingerprint(data["title"])

    concept = db.scalar(
        select(ProductConcept).where(
            ProductConcept.fingerprint == fingerprint
        )
    )

    if concept is None:
        concept = ProductConcept(
            fingerprint=fingerprint,
            title=data["title"],
            description=data["description"],
            target_users=data["target_users"],
            user_value=data["user_value"],
            product_type=data["product_type"],
            differentiation_hypothesis=data[
                "differentiation_hypothesis"
            ],
            core_capabilities=data["core_capabilities"],
            feasibility=data["feasibility"],
            evidence_strength=data["evidence_strength"],
            portfolio_score=0.0,
            status="proposed",
            pm_reasoning=data["reasoning"],
            missing_evidence=data["missing_evidence"],
        )
        db.add(concept)
        db.flush()
    else:
        # Refresh the hypothesis without resetting its lifecycle status.
        concept.title = data["title"]
        concept.description = data["description"]
        concept.target_users = data["target_users"]
        concept.user_value = data["user_value"]
        concept.product_type = data["product_type"]
        concept.differentiation_hypothesis = data[
            "differentiation_hypothesis"
        ]
        concept.core_capabilities = data["core_capabilities"]
        concept.feasibility = data["feasibility"]
        concept.evidence_strength = data["evidence_strength"]
        concept.pm_reasoning = data["reasoning"]
        concept.missing_evidence = data["missing_evidence"]
        concept.updated_at = _utcnow()
        db.flush()

    existing_links = {
        row.idea_id
        for row in db.scalars(
            select(ConceptIdea).where(
                ConceptIdea.concept_id == concept.id
            )
        ).all()
    }

    contributions = [
        (idea_id, "primary")
        for idea_id in data["primary_idea_ids"]
    ] + [
        (idea_id, "supporting")
        for idea_id in data["supporting_idea_ids"]
    ]

    for idea_id, role in contributions:
        if idea_id not in existing_links:
            db.add(
                ConceptIdea(
                    concept_id=concept.id,
                    idea_id=idea_id,
                    contribution=role,
                )
            )

    db.flush()
    return concept


def _record_overlap(
    db: Session,
    concept_a_id: int,
    concept_b_id: int,
    explanation: str,
):
    if concept_a_id == concept_b_id:
        return

    a, b = sorted((concept_a_id, concept_b_id))

    existing = db.scalar(
        select(ConceptRelationship).where(
            ConceptRelationship.concept_a_id == a,
            ConceptRelationship.concept_b_id == b,
        )
    )

    if existing is None:
        db.add(
            ConceptRelationship(
                concept_a_id=a,
                concept_b_id=b,
                relationship_type="overlap",
                similarity=1.0,
                explanation=explanation[:2000],
            )
        )


def run_portfolio_cycle(
    db: Session,
    idea_limit: int = 30,
    selection_limit: int = 3,
) -> dict:
    """Run one complete Product Manager portfolio cycle."""

    cycle = PortfolioCycle(
        status="running",
        model=get_settings().ollama_model,
    )
    db.add(cycle)
    db.commit()
    db.refresh(cycle)

    try:
        ideas = _load_ideas(db, idea_limit)
        cycle.ideas_considered = len(ideas)

        if not ideas:
            cycle.status = "completed"
            cycle.summary = "No active ideas available."
            cycle.finished_at = _utcnow()
            db.commit()

            return {
                "cycle_id": cycle.id,
                "status": cycle.status,
                "ideas_considered": 0,
                "concepts_generated": 0,
                "concepts_selected": 0,
            }

        existing = _load_existing_concepts(db)
        parsed = _call_model(ideas, existing)

        valid_ids = {idea["id"] for idea in ideas}

        candidates = []

        for raw in parsed["concepts"][:8]:
            concept = _validate_concept(raw, valid_ids)

            if concept is not None:
                candidates.append(concept)

        cycle.concepts_generated = len(candidates)
        cycle.summary = str(parsed.get("summary") or "")[:5000]

        # Persist all valid concepts, including concepts not selected.
        persisted = []

        for candidate in candidates:
            concept = _save_concept(db, candidate)
            persisted.append((concept, candidate))

        db.flush()

        # Select concepts in model-ranked order. Selected concepts must
        # have disjoint primary idea sets.
        selected = []
        claimed_primary_ids = set()
        selected_concept_ids = set()

        for concept, candidate in persisted:
            primary_ids = set(candidate["primary_idea_ids"])

            # The same persisted concept must never be selected twice.
            if concept.id in selected_concept_ids:
                continue

            # A selected product cannot reuse another product's primary ideas.
            overlap = claimed_primary_ids.intersection(primary_ids)

            if overlap:
                for previous, previous_data in selected:
                    shared = primary_ids.intersection(
                        previous_data["primary_idea_ids"]
                    )

                    if shared:
                        _record_overlap(
                            db,
                            concept.id,
                            previous.id,
                            "The concepts claim overlapping primary ideas: "
                            + ", ".join(map(str, sorted(shared))),
                        )
                continue

            if len(selected) >= selection_limit:
                break

            selected.append((concept, candidate))
            selected_concept_ids.add(concept.id)
            claimed_primary_ids.update(primary_ids)
        for rank, (concept, candidate) in enumerate(
            selected,
            start=1,
        ):
            db.add(
                PortfolioSelection(
                    cycle_id=cycle.id,
                    concept_id=concept.id,
                    rank=rank,
                    score=0.0,
                    rationale=candidate["reasoning"],
                )
            )

        cycle.concepts_selected = len(selected)
        cycle.status = "completed"
        cycle.finished_at = _utcnow()

        db.commit()

        return {
            "cycle_id": cycle.id,
            "status": cycle.status,
            "model": cycle.model,
            "ideas_considered": cycle.ideas_considered,
            "concepts_generated": cycle.concepts_generated,
            "concepts_selected": cycle.concepts_selected,
            "summary": cycle.summary,
            "selected": [
                {
                    "rank": rank,
                    "concept_id": concept.id,
                    "title": concept.title,
                    "primary_ideas": candidate["primary_idea_ids"],
                }
                for rank, (concept, candidate) in enumerate(
                    selected,
                    start=1,
                )
            ],
        }

    except Exception as exc:
        db.rollback()

        cycle = db.get(PortfolioCycle, cycle.id)

        if cycle is not None:
            cycle.status = "failed"
            cycle.errors = {"error": str(exc)[:2000]}
            cycle.finished_at = _utcnow()
            db.commit()

        raise


def portfolio_report(db: Session, limit: int = 10) -> list[dict]:
    """Return the most recent portfolio cycle and its selections."""

    cycle = db.scalar(
        select(PortfolioCycle)
        .where(PortfolioCycle.status == "completed")
        .order_by(PortfolioCycle.id.desc())
    )

    if cycle is None:
        return []

    selections = db.scalars(
        select(PortfolioSelection)
        .where(PortfolioSelection.cycle_id == cycle.id)
        .order_by(PortfolioSelection.rank)
        .limit(limit)
    ).all()

    output = []

    for selection in selections:
        concept = db.get(ProductConcept, selection.concept_id)

        if concept is None:
            continue

        output.append({
            "rank": selection.rank,
            "concept_id": concept.id,
            "title": concept.title,
            "description": concept.description,
            "product_type": concept.product_type,
            "target_users": concept.target_users or [],
            "feasibility": concept.feasibility,
            "evidence_strength": concept.evidence_strength,
            "rationale": selection.rationale,
            "status": concept.status,
        })

    return output


def concept_detail(db: Session, concept_id: int) -> dict | None:
    """Return a product concept and all its supporting Idea Bank evidence."""

    concept = db.get(ProductConcept, concept_id)

    if concept is None:
        return None

    links = db.scalars(
        select(ConceptIdea).where(
            ConceptIdea.concept_id == concept_id
        )
    ).all()

    ideas = []

    for link in links:
        idea = db.get(Idea, link.idea_id)

        if idea is None:
            continue

        signals = db.scalars(
            select(Signal)
            .join(
                IdeaSignal,
                IdeaSignal.signal_id == Signal.id,
            )
            .where(IdeaSignal.idea_id == idea.id)
        ).all()

        ideas.append({
            "idea_id": idea.id,
            "role": link.contribution,
            "statement": idea.statement,
            "evidence_count": idea.evidence_count,
            "signals": [
                {
                    "signal_id": signal.id,
                    "title": signal.title,
                    "url": signal.url,
                }
                for signal in signals
            ],
        })

    return {
        "id": concept.id,
        "title": concept.title,
        "description": concept.description,
        "target_users": concept.target_users,
        "user_value": concept.user_value,
        "product_type": concept.product_type,
        "differentiation_hypothesis": concept.differentiation_hypothesis,
        "core_capabilities": concept.core_capabilities,
        "feasibility": concept.feasibility,
        "evidence_strength": concept.evidence_strength,
        "status": concept.status,
        "reasoning": concept.pm_reasoning,
        "missing_evidence": concept.missing_evidence,
        "ideas": ideas,
    }
