import json
import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select, func
from forge.db import init_db, SessionLocal
from forge.models import Signal, Opportunity, CollectionRun
from forge.pipeline import collect_all, analyze_all, run_once
from forge.semantic import (
    embed_signals,
    cluster_signals,
    cluster_report,
)
from forge.idea_bank import sync_idea_bank, idea_report
from forge.models import Idea

app = typer.Typer(help="Project Forge: local-first autonomous software opportunity discovery.")
console = Console()


@app.command()
def init():
    """Create the local database and initialise Forge."""
    init_db()
    console.print("[green]Forge database initialised.[/green]")


@app.command()
def collect():
    """Collect public signals from configured sources."""
    init_db()
    result = collect_all()
    console.print_json(json.dumps(result))


@app.command()
def analyze(limit: int = typer.Option(100, min=1, max=1000)):
    """Analyse pending signals with Ollama, falling back to heuristics if unavailable."""
    init_db()
    def show_progress(completed, total, batch_index, batch_total):
        console.print(f"[cyan]Analysed {completed}/{total} signals "
                      f"(batch {batch_index}/{batch_total})[/cyan]")

    result = analyze_all(limit=limit, progress=show_progress)
    console.print_json(json.dumps(result))


@app.command()
def run():
    """Run one complete collect-and-analyse cycle."""
    init_db()
    def show_progress(completed, total, batch_index, batch_total):
        console.print(f"[cyan]Analysed {completed}/{total} signals "
                      f"(batch {batch_index}/{batch_total})[/cyan]")

    result = run_once(progress=show_progress)
    console.print_json(json.dumps(result))

@app.command()
def embed(
    limit: int = typer.Option(1000, min=1, max=100000),
    refresh: bool = typer.Option(
        False,
        help="Regenerate embeddings for all qualified signals.",
    ),
):
    """Generate local embeddings for qualified problem statements."""
    init_db()
    db = SessionLocal()

    try:
        def progress(done, total):
            console.print(
                f"[cyan]Embedded {done}/{total} qualified signals[/cyan]"
            )

        result = embed_signals(
            db,
            limit=limit,
            progress=progress,
            refresh=refresh,
        )

        console.print_json(json.dumps(result))

    finally:
        db.close()

@app.command()
def cluster(
    threshold: float | None = typer.Option(
        None,
        min=0.01,
        max=1.0,
    )
):
    """Build semantic problem clusters from stored embeddings."""
    init_db()
    db = SessionLocal()

    try:
        result = cluster_signals(
            db,
            threshold=threshold,
        )

        console.print_json(json.dumps(result))

    finally:
        db.close()


@app.command("clusters")
def show_clusters(
    limit: int = typer.Option(30, min=1, max=500)
):
    """Display semantic clusters and representative evidence."""
    init_db()
    db = SessionLocal()

    try:
        rows = cluster_report(db, limit=limit)

        table = Table(
            title="Project Forge — Semantic Problem Clusters"
        )

        table.add_column("ID", justify="right")
        table.add_column("Signals", justify="right")
        table.add_column("Status")
        table.add_column("Representative signal")
        table.add_column("Sources")

        for row in rows:
            table.add_row(
                str(row["id"]),
                str(row["signals"]),
                row["status"],
                row["label"][:75],
                ", ".join(row["sources"]),
            )

            for example in row["examples"][1:]:
                table.add_row(
                    "",
                    "",
                    "",
                    f"↳ {example[:70]}",
                    "",
                )

        console.print(table)
        console.print(
            f"Total semantic clusters: {len(rows)} "
            f"(showing up to {limit})"
        )

    finally:
        db.close()


@app.command()
def report(limit: int = typer.Option(20, min=1, max=200)):
    """Show the highest-ranked discovered opportunities."""
    init_db()
    db = SessionLocal()
    try:
        table = Table(title="Project Forge — Discovered Opportunities")
        table.add_column("Score", justify="right")
        table.add_column("Signals", justify="right")
        table.add_column("Sources", justify="right")
        table.add_column("Category")
        table.add_column("Opportunity")
        rows = db.scalars(
            select(Opportunity).order_by(Opportunity.score.desc()).limit(limit)
        ).all()
        for row in rows:
            table.add_row(
                f"{row.score:.1f}", str(row.signal_count), str(row.source_count),
                row.category, row.title[:75]
            )
        console.print(table)
        console.print(f"Total signals: {db.scalar(select(func.count(Signal.id))) or 0}")
        console.print(f"Total opportunities: {db.scalar(select(func.count(Opportunity.id))) or 0}")
    finally:
        db.close()


@app.command()
def stats():
    """Show collection and database statistics."""
    init_db()
    db = SessionLocal()
    try:
        values = {
            "signals": db.scalar(select(func.count(Signal.id))) or 0,
            "pending_analysis": db.scalar(select(func.count(Signal.id)).where(
                Signal.analysis_status == "pending"
            )) or 0,
            "opportunities": db.scalar(select(func.count(Opportunity.id))) or 0,
            "collection_runs": db.scalar(select(func.count(CollectionRun.id))) or 0,
        }
        console.print_json(json.dumps(values))
    finally:
        db.close()


@app.command()
def ideas_sync(
    limit: int = typer.Option(1000, min=1, max=100000),
):
    """Synchronize qualified signals into the persistent Idea Bank."""
    init_db()
    db = SessionLocal()

    try:
        result = sync_idea_bank(db, limit=limit)
        console.print_json(json.dumps(result))
    finally:
        db.close()


@app.command("ideas")
def show_ideas(
    limit: int = typer.Option(50, min=1, max=500),
):
    """Display normalized ideas and their supporting evidence."""
    init_db()
    db = SessionLocal()

    try:
        rows = idea_report(db, limit=limit)

        table = Table(title="Project Forge — Idea Bank")
        table.add_column("ID", justify="right")
        table.add_column("Evidence", justify="right")
        table.add_column("Confidence")
        table.add_column("Category")
        table.add_column("Problem")

        for row in rows:
            table.add_row(
                str(row["id"]),
                str(row["evidence_count"]),
                row["confidence"],
                row["category"],
                row["statement"][:85],
            )

        console.print(table)

        for row in rows:
            console.print(f"\n[bold]Idea {row['id']}[/bold]")
            console.print(row["statement"])
            console.print(
                f"Supporting signals: {len(row['signals'])}"
            )

            for signal in row["signals"]:
                console.print(
                    f"  • #{signal['id']} {signal['title'][:100]}"
                )
                console.print(f"    {signal['url']}")

    finally:
        db.close()


if __name__ == "__main__":
    app()
