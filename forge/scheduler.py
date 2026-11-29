import time
from datetime import datetime
from rich.console import Console
from forge.pipeline import run_once
from forge.db import init_db

console = Console()


def main():
    init_db()
    console.print("[green]Forge continuous discovery loop started.[/green]")
    while True:
        started = datetime.now()
        try:
            result = run_once()
            console.print(f"[cyan]{started.isoformat()}[/cyan] {result}")
        except Exception as exc:
            console.print(f"[red]Cycle failed: {exc}[/red]")
        # Initial default: run every 6 hours. Configure via CLI in a later milestone.
        time.sleep(6 * 60 * 60)


if __name__ == "__main__":
    main()
