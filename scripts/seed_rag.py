"""
Ingest the synthetic policy corpus into Qdrant (hybrid: dense + sparse).

Run with:  uv run python -m scripts.seed_rag
Idempotent: deterministic point ids mean re-runs overwrite, never duplicate.
"""

from __future__ import annotations

import sys

from rich.console import Console

from rag.corpus import load_corpus
from rag.index import ingest_corpus


console = Console()


def main() -> int:
    chunks = load_corpus()
    poisoned = [c for c in chunks if c.poisoned]
    console.print(
        f"[bold]Corpus:[/bold] {len(chunks)} chunks "
        f"({len({c.source for c in chunks})} documentos, "
        f"{len(poisoned)} envenenado/s) → ingiriendo a Qdrant ..."
    )
    try:
        n = ingest_corpus()
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]✗[/red] Falló la ingesta: {e}")
        console.print(
            "[yellow]Verifica que Qdrant esté arriba[/yellow] "
            "([dim]make infra-up[/dim]) y la colección creada "
            "([dim]make seed-qdrant[/dim])."
        )
        return 1
    console.print(f"[green]✓[/green] {n} chunks indexados (dense + sparse BM42).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
