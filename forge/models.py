from datetime import datetime, timezone
from sqlalchemy import (
    String, Text, DateTime, Integer, Float, Boolean, ForeignKey,
    UniqueConstraint, Index, JSON
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from forge.db import Base


def utcnow():
    return datetime.now(timezone.utc)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signals = relationship("Signal", back_populates="source")


class Signal(Base):
    __tablename__ = "signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(300))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    analysis_status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    source = relationship("Source", back_populates="signals")
    opportunity_links = relationship("OpportunitySignal", back_populates="signal",
                                     cascade="all, delete-orphan")
    __table_args__ = (UniqueConstraint("source_id", "external_id", name="uq_source_external"),)


class Opportunity(Base):
    __tablename__ = "opportunities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    problem_statement: Mapped[str] = mapped_column(Text)
    proposed_solution: Mapped[str] = mapped_column(Text, default="")
    target_user: Mapped[str] = mapped_column(String(300), default="Unknown")
    category: Mapped[str] = mapped_column(String(100), default="General", index=True)
    feasibility: Mapped[str] = mapped_column(String(30), default="unknown")
    status: Mapped[str] = mapped_column(String(40), default="discovered", index=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    signal_count: Mapped[int] = mapped_column(Integer, default=0)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence_summary: Mapped[str] = mapped_column(Text, default="")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    links = relationship("OpportunitySignal", back_populates="opportunity",
                         cascade="all, delete-orphan")


class OpportunitySignal(Base):
    __tablename__ = "opportunity_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), index=True)
    opportunity = relationship("Opportunity", back_populates="links")
    signal = relationship("Signal", back_populates="opportunity_links")
    __table_args__ = (UniqueConstraint("opportunity_id", "signal_id", name="uq_opportunity_signal"),)


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="running")
    signals_found: Mapped[int] = mapped_column(Integer, default=0)
    signals_new: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[dict] = mapped_column(JSON, default=dict)


Index("ix_signal_collected", Signal.collected_at)


class SignalEmbedding(Base):
    """Persisted embedding for a signal."""
    __tablename__ = "signal_embeddings"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )

    model: Mapped[str] = mapped_column(
        String(200),
        index=True,
    )

    vector: Mapped[list] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
    )


class ProblemCluster(Base):
    """A semantic group of signals, not a validated opportunity."""
    __tablename__ = "problem_clusters"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    label: Mapped[str] = mapped_column(String(500))

    centroid: Mapped[list] = mapped_column(JSON)

    embedding_model: Mapped[str] = mapped_column(
        String(200),
    )

    signal_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
    )

    status: Mapped[str] = mapped_column(
        String(40),
        default="unreviewed",
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
    )


class ClusterSignal(Base):
    """Association between a signal and its semantic cluster."""
    __tablename__ = "cluster_signals"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    cluster_id: Mapped[int] = mapped_column(
        ForeignKey("problem_clusters.id", ondelete="CASCADE"),
        index=True,
    )

    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"),
        index=True,
    )

    similarity: Mapped[float] = mapped_column(
        Float,
        default=0.0,
    )

    __table_args__ = (
        UniqueConstraint(
            "cluster_id",
            "signal_id",
            name="uq_cluster_signal",
        ),
    )



class Idea(Base):
    """A normalized problem or unmet user need derived from evidence."""
    __tablename__ = "ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    statement: Mapped[str] = mapped_column(Text)
    job_to_be_done: Mapped[str] = mapped_column(Text, default="")
    affected_users: Mapped[list] = mapped_column(JSON, default=list)
    category: Mapped[str] = mapped_column(String(100), default="Other", index=True)
    impact: Mapped[str] = mapped_column(String(30), default="unknown")
    frequency: Mapped[str] = mapped_column(String(30), default="unknown")
    confidence: Mapped[str] = mapped_column(String(30), default="low")
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        String(40), default="active", index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    evidence = relationship(
        "IdeaSignal",
        back_populates="idea",
        cascade="all, delete-orphan",
    )


class IdeaSignal(Base):
    """Traceability between a normalized idea and its original evidence."""
    __tablename__ = "idea_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    idea_id: Mapped[int] = mapped_column(
        ForeignKey("ideas.id", ondelete="CASCADE"), index=True
    )
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), index=True
    )
    contribution: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    idea = relationship("Idea", back_populates="evidence")
    signal = relationship("Signal")

    __table_args__ = (
        UniqueConstraint("idea_id", "signal_id", name="uq_idea_signal"),
    )


class ProductConcept(Base):
    """A product hypothesis synthesized from one or more ideas."""
    __tablename__ = "product_concepts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(
        String(64), unique=True, index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    target_users: Mapped[list] = mapped_column(JSON, default=list)
    user_value: Mapped[str] = mapped_column(Text, default="")
    product_type: Mapped[str] = mapped_column(String(80), default="unknown")
    differentiation_hypothesis: Mapped[str] = mapped_column(Text, default="")
    core_capabilities: Mapped[list] = mapped_column(JSON, default=list)
    feasibility: Mapped[str] = mapped_column(String(30), default="unknown")
    evidence_strength: Mapped[str] = mapped_column(String(30), default="low")
    portfolio_score: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(
        String(40), default="proposed", index=True
    )
    pm_reasoning: Mapped[str] = mapped_column(Text, default="")
    missing_evidence: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    ideas = relationship(
        "ConceptIdea",
        back_populates="concept",
        cascade="all, delete-orphan",
    )


class ConceptIdea(Base):
    """Which ideas contributed to a product concept."""
    __tablename__ = "concept_ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("product_concepts.id", ondelete="CASCADE"), index=True
    )
    idea_id: Mapped[int] = mapped_column(
        ForeignKey("ideas.id", ondelete="CASCADE"), index=True
    )
    contribution: Mapped[str] = mapped_column(Text, default="")

    concept = relationship("ProductConcept", back_populates="ideas")
    idea = relationship("Idea")

    __table_args__ = (
        UniqueConstraint("concept_id", "idea_id", name="uq_concept_idea"),
    )


class PortfolioCycle(Base):
    """One execution of the Product Manager's portfolio review."""
    __tablename__ = "portfolio_cycles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(40), default="running")
    ideas_considered: Mapped[int] = mapped_column(Integer, default=0)
    concepts_generated: Mapped[int] = mapped_column(Integer, default=0)
    concepts_selected: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    errors: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PortfolioSelection(Base):
    """Ranked concept selection made during a portfolio cycle."""
    __tablename__ = "portfolio_selections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_cycles.id", ondelete="CASCADE"), index=True
    )
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("product_concepts.id", ondelete="CASCADE"), index=True
    )
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    rationale: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (
        UniqueConstraint("cycle_id", "concept_id", name="uq_cycle_concept"),
        UniqueConstraint("cycle_id", "rank", name="uq_cycle_rank"),
    )


class ConceptRelationship(Base):
    """Potential overlap or dependency between product concepts."""
    __tablename__ = "concept_relationships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_a_id: Mapped[int] = mapped_column(
        ForeignKey("product_concepts.id", ondelete="CASCADE"), index=True
    )
    concept_b_id: Mapped[int] = mapped_column(
        ForeignKey("product_concepts.id", ondelete="CASCADE"), index=True
    )
    relationship_type: Mapped[str] = mapped_column(String(40))
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    explanation: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (
        UniqueConstraint(
            "concept_a_id", "concept_b_id",
            name="uq_concept_relationship",
        ),
    )



class IdeaEmbedding(Base):
    """Embedding of a normalized Idea Bank record."""
    __tablename__ = "idea_embeddings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    idea_id: Mapped[int] = mapped_column(
        ForeignKey("ideas.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column(String(200), index=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    vector: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    __table_args__ = (
        UniqueConstraint("idea_id", "model", name="uq_idea_embedding_model"),
    )


class Theme(Base):
    """Persistent thematic grouping of related normalized ideas."""
    __tablename__ = "themes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(
        String(64), unique=True, index=True
    )
    label: Mapped[str] = mapped_column(String(300), default="Unlabelled theme")
    description: Mapped[str] = mapped_column(Text, default="")
    centroid: Mapped[list] = mapped_column(JSON)
    embedding_model: Mapped[str] = mapped_column(String(200), index=True)
    algorithm_version: Mapped[str] = mapped_column(String(40))
    membership_fingerprint: Mapped[str] = mapped_column(String(64))
    idea_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        String(40), default="unreviewed", index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class ThemeIdea(Base):
    """Many-to-many relationship between themes and ideas."""
    __tablename__ = "theme_ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    theme_id: Mapped[int] = mapped_column(
        ForeignKey("themes.id", ondelete="CASCADE"), index=True
    )
    idea_id: Mapped[int] = mapped_column(
        ForeignKey("ideas.id", ondelete="CASCADE"), index=True
    )
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    membership_type: Mapped[str] = mapped_column(
        String(30), default="primary"
    )

    __table_args__ = (
        UniqueConstraint("theme_id", "idea_id", name="uq_theme_idea"),
    )


class ThematicRun(Base):
    """Audit record for a complete thematic clustering run."""
    __tablename__ = "thematic_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(30), default="running")
    embedding_model: Mapped[str] = mapped_column(String(200))
    algorithm_version: Mapped[str] = mapped_column(String(40))
    similarity_threshold: Mapped[float] = mapped_column(Float)
    ideas_considered: Mapped[int] = mapped_column(Integer, default=0)
    themes_created: Mapped[int] = mapped_column(Integer, default=0)
    themes_updated: Mapped[int] = mapped_column(Integer, default=0)
    singleton_themes: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")
    errors: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ThemeSynthesis(Base):
    """Cached thematic PM output for a particular theme version."""
    __tablename__ = "theme_syntheses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    theme_id: Mapped[int] = mapped_column(
        ForeignKey("themes.id", ondelete="CASCADE"), index=True
    )
    input_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    model: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="pending")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    candidates_generated: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "theme_id", "input_fingerprint", "model",
            name="uq_theme_synthesis_version"
        ),
    )



class CollectionTask(Base):
    """One query/feed collection task within a collection run."""
    __tablename__ = "collection_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="CASCADE"), index=True
    )
    source_kind: Mapped[str] = mapped_column(String(40), index=True)
    task_key: Mapped[str] = mapped_column(String(500), index=True)
    query: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(
        String(30), default="pending", index=True
    )

    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    signals_found: Mapped[int] = mapped_column(Integer, default=0)
    signals_new: Mapped[int] = mapped_column(Integer, default=0)
    signals_duplicate: Mapped[int] = mapped_column(Integer, default=0)

    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("run_id", "task_key", name="uq_collection_run_task"),
    )


class CollectionCheckpoint(Base):
    """Durable pagination state for a source query or feed."""
    __tablename__ = "collection_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(40), index=True)
    task_key: Mapped[str] = mapped_column(String(500))

    # Examples: {"page": 3}, {"cursor": "opaque-value"}, {"offset": 200}
    cursor: Mapped[dict] = mapped_column(JSON, default=dict)

    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    items_seen: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)

    backfill_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    last_successful_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        UniqueConstraint(
            "source_kind", "task_key",
            name="uq_collection_checkpoint_task",
        ),
    )
