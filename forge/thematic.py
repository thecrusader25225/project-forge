
"""Persistent thematic clustering for the Project Forge Idea Bank."""

from __future__ import annotations

import hashlib
import heapq
import json
import math
from datetime import datetime, timezone

import httpx
import numpy as np

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from forge.config import get_settings
from forge.models import (
    Idea,
    IdeaEmbedding,
    Theme,
    ThemeIdea,
    ThematicRun,
)


ALGORITHM_VERSION = "complete-link-v1"


def _utcnow():
    return datetime.now(timezone.utc)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def idea_text(idea: Idea) -> str:
    """Create a stable semantic representation of a normalized idea."""
    affected_users = idea.affected_users or []
    if not isinstance(affected_users, list):
        affected_users = [str(affected_users)]

    parts = [
        f"Problem: {idea.statement or ''}",
        f"Job to be done: {idea.job_to_be_done or ''}",
        f"Users: {', '.join(str(x) for x in affected_users)}",
        f"Category: {idea.category or ''}",
        f"Impact: {idea.impact or ''}",
        f"Frequency: {idea.frequency or ''}",
    ]

    return "\n".join(parts).strip()


def _idea_content_hash(idea: Idea) -> str:
    return _hash(idea_text(idea))


class IdeaEmbedder:
    """Generate embeddings through the local Ollama API."""

    def __init__(self):
        self.settings = get_settings()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.settings.ollama_enabled:
            raise RuntimeError(
                "Idea embeddings require Ollama to be enabled."
            )

        endpoint = (
            f"{self.settings.ollama_base_url.rstrip('/')}/api/embed"
        )

        with httpx.Client(
            timeout=self.settings.ollama_timeout_seconds
        ) as client:
            response = client.post(
                endpoint,
                json={
                    "model": self.settings.ollama_embedding_model,
                    "input": texts,
                },
            )
            response.raise_for_status()
            payload = response.json()

        vectors = payload.get("embeddings")

        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise RuntimeError(
                "Ollama returned an unexpected embedding response."
            )

        if any(not isinstance(vector, list) or not vector for vector in vectors):
            raise RuntimeError("Ollama returned an invalid embedding.")

        return vectors


def embed_ideas(
    db: Session,
    embedder: IdeaEmbedder | None = None,
    limit: int = 5000,
    progress=None,
) -> dict:
    """Embed new or modified ideas and persist each completed batch."""
    settings = get_settings()
    embedder = embedder or IdeaEmbedder()

    ideas = db.scalars(
        select(Idea).order_by(Idea.id).limit(limit)
    ).all()

    existing_rows = db.scalars(
        select(IdeaEmbedding).where(
            IdeaEmbedding.model == settings.ollama_embedding_model
        )
    ).all()

    existing = {row.idea_id: row for row in existing_rows}

    pending = []

    for idea in ideas:
        row = existing.get(idea.id)
        content_hash = _idea_content_hash(idea)

        if row is None or row.content_hash != content_hash:
            pending.append((idea, content_hash))

    batch_size = max(1, settings.embedding_batch_size)
    embedded = 0

    for offset in range(0, len(pending), batch_size):
        batch = pending[offset:offset + batch_size]

        vectors = embedder.embed([
            idea_text(idea) for idea, _ in batch
        ])

        for (idea, content_hash), vector in zip(batch, vectors):
            row = existing.get(idea.id)

            if row is None:
                row = IdeaEmbedding(
                    idea_id=idea.id,
                    model=settings.ollama_embedding_model,
                    content_hash=content_hash,
                    vector=vector,
                )
                db.add(row)
                existing[idea.id] = row
            else:
                row.content_hash = content_hash
                row.vector = vector

        db.commit()
        embedded += len(batch)

        if progress:
            progress(embedded, len(pending))

    return {
        "ideas_seen": len(ideas),
        "embedded": embedded,
        "already_current": len(ideas) - len(pending),
        "embedding_model": settings.ollama_embedding_model,
    }


def _normalise_vectors(vectors: list[list[float]]) -> np.ndarray:
    matrix = np.asarray(vectors, dtype=np.float32)

    if matrix.ndim != 2 or matrix.shape[0] == 0:
        raise ValueError("Expected a non-empty 2D embedding matrix.")

    if not np.isfinite(matrix).all():
        raise ValueError("Embedding matrix contains non-finite values.")

    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0

    return matrix / norms


def _complete_link_clusters(
    similarity: np.ndarray,
    threshold: float,
) -> list[list[int]]:
    """
    Agglomerative complete-link clustering.

    The similarity between two clusters is the minimum pairwise
    similarity across their members. This prevents chaining.
    """
    count = similarity.shape[0]

    if count == 0:
        return []

    if count == 1:
        return [[0]]

    active: dict[int, set[int]] = {
        index: {index}
        for index in range(count)
    }

    heap = []

    for left in range(count):
        for right in range(left + 1, count):
            score = float(similarity[left, right])
            heapq.heappush(heap, (-score, left, right))

    next_cluster_id = count

    while heap:
        negative_score, left, right = heapq.heappop(heap)
        score = -negative_score

        if score < threshold:
            break

        if left not in active or right not in active:
            continue

        merged_members = active.pop(left) | active.pop(right)
        new_id = next_cluster_id
        next_cluster_id += 1

        active[new_id] = merged_members

        for other_id, other_members in list(active.items()):
            if other_id == new_id:
                continue

            left_indices = list(merged_members)
            right_indices = list(other_members)

            cross_scores = similarity[
                np.ix_(left_indices, right_indices)
            ]

            complete_link_score = float(np.min(cross_scores))

            a, b = sorted((new_id, other_id))

            heapq.heappush(
                heap,
                (-complete_link_score, a, b),
            )

    return sorted(
        (sorted(members) for members in active.values()),
        key=lambda members: (members[0], len(members)),
    )


def _membership_fingerprint(ideas: list[Idea]) -> str:
    values = sorted(
        f"{idea.id}:{idea.fingerprint}"
        for idea in ideas
    )
    return _hash("|".join(values))


def _cluster_centroid(vectors: np.ndarray, indices: list[int]) -> list[float]:
    centroid = vectors[indices].mean(axis=0)
    norm = float(np.linalg.norm(centroid))

    if norm:
        centroid = centroid / norm

    return centroid.astype(float).tolist()


def _cluster_similarity(
    similarity: np.ndarray,
    indices: list[int],
    index: int,
) -> float:
    others = [other for other in indices if other != index]

    if not others:
        return 1.0

    return float(np.mean(similarity[index, others]))


def _match_old_themes(
    old_members: dict[int, set[int]],
    new_members: list[set[int]],
    minimum_jaccard: float = 0.25,
) -> dict[int, int]:
    """Greedily match new clusters to old theme IDs using membership overlap."""
    candidates = []

    for new_index, new_set in enumerate(new_members):
        for theme_id, old_set in old_members.items():
            union = new_set | old_set

            if not union:
                continue

            score = len(new_set & old_set) / len(union)

            if score >= minimum_jaccard:
                candidates.append((score, new_index, theme_id))

    candidates.sort(reverse=True)

    matched_new = set()
    matched_old = set()
    result = {}

    for score, new_index, theme_id in candidates:
        if new_index in matched_new or theme_id in matched_old:
            continue

        result[new_index] = theme_id
        matched_new.add(new_index)
        matched_old.add(theme_id)

    return result


def build_themes(
    db: Session,
    threshold: float = 0.82,
    minimum_jaccard: float = 0.25,
) -> dict:
    """Rebuild thematic memberships while preserving stable Theme records."""
    if not 0.0 < threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1.")

    settings = get_settings()

    run = ThematicRun(
        status="running",
        embedding_model=settings.ollama_embedding_model,
        algorithm_version=ALGORITHM_VERSION,
        similarity_threshold=threshold,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        rows = db.execute(
            select(IdeaEmbedding, Idea)
            .join(Idea, Idea.id == IdeaEmbedding.idea_id)
            .where(
                IdeaEmbedding.model == settings.ollama_embedding_model
            )
            .order_by(Idea.id)
        ).all()

        if not rows:
            run.status = "completed"
            run.summary = "No embedded ideas were available."
            run.finished_at = _utcnow()
            db.commit()

            return {
                "run_id": run.id,
                "ideas_considered": 0,
                "themes": 0,
                "themes_created": 0,
                "themes_updated": 0,
                "singletons": 0,
            }

        embeddings = [row.vector for row, _ in rows]
        ideas = [idea for _, idea in rows]

        vectors = _normalise_vectors(embeddings)
        similarity = vectors @ vectors.T
        np.clip(similarity, -1.0, 1.0, out=similarity)

        clusters = _complete_link_clusters(similarity, threshold)
        new_member_sets = [
            {ideas[index].id for index in cluster}
            for cluster in clusters
        ]

        old_themes = db.scalars(select(Theme)).all()

        old_members: dict[int, set[int]] = {}

        for theme in old_themes:
            old_members[theme.id] = set(
                db.scalars(
                    select(ThemeIdea.idea_id).where(
                        ThemeIdea.theme_id == theme.id
                    )
                ).all()
            )

        matched = _match_old_themes(
            old_members,
            new_member_sets,
            minimum_jaccard,
        )

        theme_by_id = {theme.id: theme for theme in old_themes}
        active_theme_ids = set()
        created = 0
        updated = 0

        # Replace derived memberships; ideas and embeddings remain untouched.
        db.execute(delete(ThemeIdea))

        for cluster_index, cluster_indices in enumerate(clusters):
            cluster_ideas = [ideas[index] for index in cluster_indices]
            member_ids = new_member_sets[cluster_index]

            membership_hash = _membership_fingerprint(cluster_ideas)
            centroid = _cluster_centroid(vectors, cluster_indices)

            representative = max(
                cluster_ideas,
                key=lambda idea: len((idea.statement or "").split()),
            )

            label = (
                f"{representative.category or 'General'}: "
                f"{(representative.statement or 'Unlabelled')[:220]}"
            )

            theme_id = matched.get(cluster_index)

            if theme_id is None:
                theme = Theme(
                    fingerprint=membership_hash,
                    label=label,
                    description="",
                    centroid=centroid,
                    embedding_model=settings.ollama_embedding_model,
                    algorithm_version=ALGORITHM_VERSION,
                    membership_fingerprint=membership_hash,
                    idea_count=len(cluster_ideas),
                    status="unreviewed",
                )
                db.add(theme)
                db.flush()
                created += 1
            else:
                theme = theme_by_id[theme_id]
                active_theme_ids.add(theme_id)

                membership_changed = (
                    theme.membership_fingerprint != membership_hash
                )

                theme.fingerprint = membership_hash
                theme.centroid = centroid
                theme.embedding_model = settings.ollama_embedding_model
                theme.algorithm_version = ALGORITHM_VERSION
                theme.membership_fingerprint = membership_hash
                theme.idea_count = len(cluster_ideas)
                theme.updated_at = _utcnow()

                if membership_changed:
                    theme.label = label
                    theme.description = ""
                    theme.status = "needs_review"

                updated += 1

            active_theme_ids.add(theme.id)

            for index in cluster_indices:
                idea = ideas[index]

                db.add(
                    ThemeIdea(
                        theme_id=theme.id,
                        idea_id=idea.id,
                        similarity=_cluster_similarity(
                            similarity,
                            cluster_indices,
                            index,
                        ),
                        membership_type="primary",
                    )
                )

        for theme in old_themes:
            if theme.id not in active_theme_ids:
                theme.status = "dormant"
                theme.updated_at = _utcnow()

        singleton_count = sum(
            1 for cluster in clusters if len(cluster) == 1
        )

        run.status = "completed"
        run.ideas_considered = len(ideas)
        run.themes_created = created
        run.themes_updated = updated
        run.singleton_themes = singleton_count
        run.summary = (
            f"Built {len(clusters)} themes from {len(ideas)} ideas "
            f"using {ALGORITHM_VERSION} at threshold {threshold}."
        )
        run.finished_at = _utcnow()

        db.commit()

        return {
            "run_id": run.id,
            "ideas_considered": len(ideas),
            "themes": len(clusters),
            "themes_created": created,
            "themes_updated": updated,
            "singletons": singleton_count,
            "threshold": threshold,
            "algorithm": ALGORITHM_VERSION,
        }

    except Exception as exc:
        db.rollback()

        failed_run = db.get(ThematicRun, run.id)

        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.errors = {"error": str(exc)}
            failed_run.finished_at = _utcnow()
            db.commit()

        raise


def theme_report(db: Session, limit: int = 50) -> list[dict]:
    """Return themes with their member ideas and evidence counts."""
    themes = db.scalars(
        select(Theme)
        .where(Theme.status != "dormant")
        .order_by(Theme.idea_count.desc(), Theme.id)
        .limit(limit)
    ).all()

    output = []

    for theme in themes:
        members = db.execute(
            select(ThemeIdea, Idea)
            .join(Idea, Idea.id == ThemeIdea.idea_id)
            .where(ThemeIdea.theme_id == theme.id)
            .order_by(ThemeIdea.similarity.desc(), Idea.id)
        ).all()

        output.append({
            "id": theme.id,
            "label": theme.label,
            "description": theme.description,
            "idea_count": theme.idea_count,
            "status": theme.status,
            "ideas": [
                {
                    "id": idea.id,
                    "statement": idea.statement,
                    "category": idea.category,
                    "evidence_count": idea.evidence_count,
                    "similarity": round(link.similarity, 4),
                }
                for link, idea in members
            ],
        })

    return output


def theme_detail(db: Session, theme_id: int) -> dict | None:
    """Return one theme and all of its normalized ideas."""
    theme = db.get(Theme, theme_id)

    if theme is None:
        return None

    members = db.execute(
        select(ThemeIdea, Idea)
        .join(Idea, Idea.id == ThemeIdea.idea_id)
        .where(ThemeIdea.theme_id == theme_id)
        .order_by(ThemeIdea.similarity.desc(), Idea.id)
    ).all()

    return {
        "id": theme.id,
        "label": theme.label,
        "description": theme.description,
        "idea_count": theme.idea_count,
        "status": theme.status,
        "algorithm_version": theme.algorithm_version,
        "embedding_model": theme.embedding_model,
        "ideas": [
            {
                "id": idea.id,
                "statement": idea.statement,
                "job_to_be_done": idea.job_to_be_done,
                "affected_users": idea.affected_users,
                "category": idea.category,
                "impact": idea.impact,
                "frequency": idea.frequency,
                "evidence_count": idea.evidence_count,
                "similarity": round(link.similarity, 4),
            }
            for link, idea in members
        ],
    }
