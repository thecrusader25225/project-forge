
"""Local semantic embeddings and deterministic cosine-based clustering."""
from __future__ import annotations

import math

import httpx
from sqlalchemy import select, delete
from sqlalchemy.orm import Session

from forge.config import get_settings
from forge.models import Signal, SignalEmbedding, ProblemCluster, ClusterSignal


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Measure semantic vector similarity using cosine similarity."""
    if not a or len(a) != len(b):
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))

    if not norm_a or not norm_b:
        return 0.0

    return dot / (norm_a * norm_b)

def signal_text(signal: Signal) -> str:
    """Prepare a qualified, normalized problem description for embedding."""
    analysis = signal.analysis or {}

    if not analysis.get("is_product_opportunity_candidate"):
        raise ValueError(f"Signal {signal.id} is not qualified for embedding")

    return (
        f"Category: {analysis.get('category', 'Other')}\n"
        f"Problem: {analysis.get('problem_statement', '')}\n"
        f"Affected user: {analysis.get('affected_user', 'Not established')}\n"
        f"Target user: {analysis.get('target_user', 'Not established')}"
    )


class OllamaEmbedder:
    """Generate embeddings using a locally running Ollama instance."""

    def __init__(self):
        self.settings = get_settings()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.settings.ollama_enabled:
            raise RuntimeError(
                "Ollama is disabled; semantic embeddings require local Ollama"
            )

        url = (
            f"{self.settings.ollama_base_url.rstrip('/')}/api/embed"
        )

        with httpx.Client(
            timeout=self.settings.ollama_timeout_seconds
        ) as client:
            response = client.post(
                url,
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
                "Ollama returned an unexpected embedding response"
            )

        if any(not isinstance(v, list) or not v for v in vectors):
            raise RuntimeError(
                "Ollama returned an empty or invalid embedding"
            )

        return vectors



def embed_signals(
    db: Session,
    embedder: OllamaEmbedder | None = None,
    limit: int = 1000,
    progress=None,
    refresh: bool = False,
) -> dict:
    """Generate embeddings only for qualified signals."""
    settings = get_settings()
    embedder = embedder or OllamaEmbedder()

    all_signals = db.scalars(
        select(Signal).order_by(Signal.id)
    ).all()

    qualified_signals = [
        signal for signal in all_signals
        if (
            isinstance(signal.analysis, dict)
            and signal.analysis.get("qualification_version") == 1
            and signal.analysis.get("is_product_opportunity_candidate") is True
        )
    ][:limit]

    qualified_ids = {signal.id for signal in qualified_signals}

    existing_rows = db.scalars(
        select(SignalEmbedding).where(
            SignalEmbedding.signal_id.in_(qualified_ids)
        )
    ).all() if qualified_ids else []

    existing = {row.signal_id: row for row in existing_rows}

    if refresh and existing:
        db.execute(
            delete(SignalEmbedding).where(
                SignalEmbedding.signal_id.in_(qualified_ids)
            )
        )
        db.commit()
        existing = {}

    signals = [
        signal for signal in qualified_signals
        if (
            signal.id not in existing
            or existing[signal.id].model != settings.ollama_embedding_model
        )
    ]

    done = 0
    batch_size = max(1, settings.embedding_batch_size)

    for offset in range(0, len(signals), batch_size):
        batch = signals[offset:offset + batch_size]

        vectors = embedder.embed([
            signal_text(signal) for signal in batch
        ])

        for signal, vector in zip(batch, vectors):
            row = existing.get(signal.id)

            if row is None:
                row = SignalEmbedding(
                    signal_id=signal.id,
                    model=settings.ollama_embedding_model,
                    vector=vector,
                )
                db.add(row)
            else:
                row.model = settings.ollama_embedding_model
                row.vector = vector

        db.commit()
        done += len(batch)

        if progress:
            progress(done, len(signals))

    return {
        "embedded": done,
        "already_embedded": max(0, len(qualified_signals) - done),
        "qualified_signals": len(qualified_signals),
        "unqualified_signals": len(all_signals) - len(qualified_signals),
        "embedding_model": settings.ollama_embedding_model,
        "refreshed": refresh,
    }



def cluster_signals(
    db: Session,
    threshold: float | None = None,
) -> dict:
    """
    Cluster signals using greedy online centroid clustering.

    This is deterministic for a fixed signal ordering.
    """
    settings = get_settings()

    threshold = (
        settings.semantic_similarity_threshold
        if threshold is None
        else threshold
    )

    if not 0.0 < threshold <= 1.0:
        raise ValueError(
            "threshold must be in the interval (0, 1]"
        )

    all_rows = db.execute(
    select(SignalEmbedding, Signal)
    .join(Signal, Signal.id == SignalEmbedding.signal_id)
    .where(
        SignalEmbedding.model == settings.ollama_embedding_model
    )
    .order_by(Signal.id)
    ).all()

    rows = [
        (embedding, signal)
        for embedding, signal in all_rows
        if (
            isinstance(signal.analysis, dict)
            and signal.analysis.get("qualification_version") == 1
            and signal.analysis.get("is_product_opportunity_candidate") is True
        )
    ]

    if not rows:
        return {
            "clusters": 0,
            "signals_clustered": 0,
            "multi_signal_clusters": 0,
            "singletons": 0,
        }

    # Rebuild derived assignments without touching raw signals or embeddings.
    db.execute(delete(ClusterSignal))
    db.execute(delete(ProblemCluster))
    db.flush()

    clusters: list[dict] = []

    for embedding, signal in rows:
        vector = embedding.vector

        best_idx = None
        best_score = -1.0

        for idx, cluster in enumerate(clusters):
            score = cosine_similarity(
                vector,
                cluster["centroid"],
            )

            if score > best_score:
                best_idx = idx
                best_score = score

        if best_idx is None or best_score < threshold:
            clusters.append({
                "centroid": list(vector),
                "items": [(signal, 1.0)],
            })
            continue

        cluster = clusters[best_idx]
        cluster["items"].append((signal, best_score))

        # Update the centroid using a running mean.
        old = cluster["centroid"]
        count = len(cluster["items"])

        mean = [
            (old[i] * (count - 1) + vector[i]) / count
            for i in range(len(old))
        ]

        norm = math.sqrt(sum(x * x for x in mean)) or 1.0

        cluster["centroid"] = [
            x / norm for x in mean
        ]

    for cluster in clusters:
        items = cluster["items"]

        # Use a representative signal as the initial cluster label.
        representative = max(
            items,
            key=lambda pair: len(
                (pair[0].title or "").split()
            ),
        )[0]

        record = ProblemCluster(
            label=representative.title[:500],
            centroid=cluster["centroid"],
            embedding_model=settings.ollama_embedding_model,
            signal_count=len(items),
            status=(
                "recurring_candidate"
                if len(items) >= 2
                else "singleton_evidence"
            ),
        )

        db.add(record)
        db.flush()

        for signal, score in items:
            db.add(
                ClusterSignal(
                    cluster_id=record.id,
                    signal_id=signal.id,
                    similarity=float(score),
                )
            )

    db.commit()

    return {
        "clusters": len(clusters),
        "signals_clustered": len(rows),
        "multi_signal_clusters": sum(
            1 for cluster in clusters
            if len(cluster["items"]) >= 2
        ),
        "singletons": sum(
            1 for cluster in clusters
            if len(cluster["items"]) == 1
        ),
        "threshold": threshold,
        "embedding_model": settings.ollama_embedding_model,
    }


def cluster_report(db: Session, limit: int = 30) -> list[dict]:
    """Return clusters ordered by their number of supporting signals."""
    from sqlalchemy import func

    rows = db.execute(
        select(
            ProblemCluster,
            func.count(ClusterSignal.id).label("count"),
        )
        .outerjoin(
            ClusterSignal,
            ClusterSignal.cluster_id == ProblemCluster.id,
        )
        .group_by(ProblemCluster.id)
        .order_by(
            func.count(ClusterSignal.id).desc(),
            ProblemCluster.id,
        )
        .limit(limit)
    ).all()

    output = []

    for cluster, count in rows:
        members = db.scalars(
            select(Signal)
            .join(ClusterSignal)
            .where(ClusterSignal.cluster_id == cluster.id)
            .order_by(Signal.id)
        ).all()

        output.append({
            "id": cluster.id,
            "label": cluster.label,
            "signals": count,
            "status": cluster.status,
            "examples": [
                signal.title[:120]
                for signal in members[:3]
            ],
            "sources": sorted({
                signal.source.kind
                for signal in members
            }),
        })

    return output
