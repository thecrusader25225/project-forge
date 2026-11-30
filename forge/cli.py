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

from forge.product_manager import (
    run_portfolio_cycle,
    portfolio_report,
    concept_detail,
)

from forge.thematic import (
    embed_ideas,
    build_themes,
    theme_report,
    theme_detail,
)

app = typer.Typer(help="Project Forge: local-first autonomous software opportunity discovery.")

themes_app = typer.Typer(
    help="Manage the persistent thematic knowledge layer."
)
app.add_typer(themes_app, name="themes")

portfolio_app = typer.Typer(
    help="Manage Product Manager portfolio cycles and product concepts."
)

app.add_typer(portfolio_app, name="portfolio")

console = Console()


@app.command()
def init():
    """Create the local database and initialise Forge."""
    init_db()
    console.print("[green]Forge database initialised.[/green]")


@app.command()
def collect(
    target: int | None = typer.Option(
        None,
        min=1,
        max=100000,
        help="Stop after storing this many new signals.",
    ),
):
    """Collect public signals using page-level persistence and checkpoints."""
    init_db()
    result = collect_all(target=target)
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


@portfolio_app.command("run")
def portfolio_run(
    idea_limit: int = typer.Option(30, min=1, max=100),
    select: int = typer.Option(3, min=1, max=3),
):
    """Run the Product Manager and select a non-overlapping portfolio."""
    init_db()
    db = SessionLocal()

    try:
        console.print(
            "[cyan]Product Manager is reviewing the Idea Bank...[/cyan]"
        )

        result = run_portfolio_cycle(
            db,
            idea_limit=idea_limit,
            selection_limit=select,
        )

        console.print_json(json.dumps(result))

    except Exception as exc:
        console.print(f"[red]Portfolio cycle failed: {exc}[/red]")
        raise typer.Exit(code=1)

    finally:
        db.close()


@portfolio_app.command("report")
def portfolio_show_report(
    limit: int = typer.Option(10, min=1, max=50),
):
    """Display the latest selected product portfolio."""
    init_db()
    db = SessionLocal()

    try:
        rows = portfolio_report(db, limit=limit)

        if not rows:
            console.print(
                "[yellow]No completed portfolio cycle found.[/yellow]"
            )
            return

        table = Table(
            title="Project Forge — Selected Product Portfolio"
        )

        table.add_column("Rank", justify="right")
        table.add_column("ID", justify="right")
        table.add_column("Product")
        table.add_column("Type")
        table.add_column("Feasibility")
        table.add_column("Evidence")
        table.add_column("Status")

        for row in rows:
            table.add_row(
                str(row["rank"]),
                str(row["concept_id"]),
                row["title"][:55],
                row["product_type"],
                row["feasibility"],
                row["evidence_strength"],
                row["status"],
            )

        console.print(table)

        for row in rows:
            console.print(f"\n[bold]#{row['rank']} {row['title']}[/bold]")
            console.print(row["description"])
            console.print(
                f"Target users: {', '.join(row['target_users'])}"
            )
            console.print(f"Selection rationale: {row['rationale']}")

    finally:
        db.close()


@portfolio_app.command("show")
def portfolio_show_concept(
    concept_id: int = typer.Argument(..., min=1),
):
    """Inspect a product concept and trace it to original evidence."""
    init_db()
    db = SessionLocal()

    try:
        result = concept_detail(db, concept_id)

        if result is None:
            console.print(
                f"[red]Product concept {concept_id} not found.[/red]"
            )
            raise typer.Exit(code=1)

        console.print(f"\n[bold]{result['title']}[/bold]")
        console.print(f"Status: {result['status']}")
        console.print(f"Type: {result['product_type']}")
        console.print(f"Feasibility: {result['feasibility']}")
        console.print(f"Evidence: {result['evidence_strength']}")

        console.print("\n[bold]Description[/bold]")
        console.print(result["description"])

        console.print("\n[bold]Target users[/bold]")
        for user in result["target_users"]:
            console.print(f"  • {user}")

        console.print("\n[bold]User value[/bold]")
        console.print(result["user_value"])

        console.print("\n[bold]Core capabilities[/bold]")
        for capability in result["core_capabilities"]:
            console.print(f"  • {capability}")

        console.print("\n[bold]Differentiation hypothesis[/bold]")
        console.print(result["differentiation_hypothesis"])

        console.print("\n[bold]Product Manager reasoning[/bold]")
        console.print(result["reasoning"])

        console.print("\n[bold]Missing evidence[/bold]")
        for item in result["missing_evidence"]:
            console.print(f"  • {item}")

        console.print("\n[bold]Idea Bank evidence[/bold]")

        for idea in result["ideas"]:
            console.print(
                f"\n  Idea {idea['idea_id']} ({idea['role']})"
            )
            console.print(f"  {idea['statement']}")
            console.print(
                f"  Supporting signals: {idea['evidence_count']}"
            )

            for signal in idea["signals"]:
                console.print(
                    f"    • Signal #{signal['signal_id']}: "
                    f"{signal['title'][:100]}"
                )
                console.print(f"      {signal['url']}")

    finally:
        db.close()


@themes_app.command("embed")
def themes_embed(
    limit: int = typer.Option(5000, min=1, max=100000),
):
    """Generate embeddings for normalized Idea Bank records."""
    init_db()
    db = SessionLocal()

    try:
        def progress(done, total):
            console.print(
                f"[cyan]Embedded {done}/{total} ideas[/cyan]"
            )

        result = embed_ideas(
            db,
            limit=limit,
            progress=progress,
        )
        console.print_json(json.dumps(result))

    finally:
        db.close()


@themes_app.command("build")
def themes_build(
    threshold: float = typer.Option(
        0.82,
        min=0.01,
        max=1.0,
    ),
):
    """Build persistent themes using complete-link clustering."""
    init_db()
    db = SessionLocal()

    try:
        console.print(
            "[cyan]Building thematic clusters from the Idea Bank...[/cyan]"
        )
        result = build_themes(db, threshold=threshold)
        console.print_json(json.dumps(result))

    finally:
        db.close()


@themes_app.command("list")
def themes_list(
    limit: int = typer.Option(50, min=1, max=500),
):
    """List themes and their normalized idea counts."""
    init_db()
    db = SessionLocal()

    try:
        rows = theme_report(db, limit=limit)

        table = Table(title="Project Forge — Thematic Knowledge Map")
        table.add_column("ID", justify="right")
        table.add_column("Ideas", justify="right")
        table.add_column("Status")
        table.add_column("Theme")

        for row in rows:
            table.add_row(
                str(row["id"]),
                str(row["idea_count"]),
                row["status"],
                row["label"][:100],
            )

        console.print(table)
        console.print(f"Themes displayed: {len(rows)}")

    finally:
        db.close()


@themes_app.command("show")
def themes_show(
    theme_id: int = typer.Argument(..., min=1),
):
    """Inspect a theme and all of its member ideas."""
    init_db()
    db = SessionLocal()

    try:
        result = theme_detail(db, theme_id)

        if result is None:
            console.print(f"[red]Theme {theme_id} not found.[/red]")
            raise typer.Exit(code=1)

        console.print_json(json.dumps(result, ensure_ascii=False))

    finally:
        db.close()


if __name__ == "__main__":
    app()
