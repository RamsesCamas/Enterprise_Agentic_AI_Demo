"""
Idempotent Qdrant collection setup.

Creates the `inventory_policies` collection with:
  - Dense vector field "dense" of 768-dim (nomic-embed-text)
  - Sparse vector field "sparse" (filled with BM42 in Phase 2)

If the collection already exists, this is a no-op. The collection contents
(policy documents) are loaded in Phase 2 by `rag/index.py`.
"""

from __future__ import annotations

import sys

import httpx
from rich.console import Console
from tenacity import retry, stop_after_delay, wait_fixed

from core.config import get_settings


console = Console()


@retry(stop=stop_after_delay(60), wait=wait_fixed(2), reraise=True)
def _wait_for_qdrant(url: str) -> None:
    response = httpx.get(f"{url}/healthz", timeout=5.0)
    response.raise_for_status()


def _collection_exists(url: str, collection: str) -> bool:
    response = httpx.get(f"{url}/collections/{collection}", timeout=10.0)
    return response.status_code == 200


def _create_collection(url: str, collection: str) -> None:
    body = {
        "vectors": {
            "dense": {"size": 768, "distance": "Cosine"},
        },
        "sparse_vectors": {
            "sparse": {},
        },
    }
    response = httpx.put(
        f"{url}/collections/{collection}",
        json=body,
        timeout=30.0,
    )
    response.raise_for_status()


def main() -> int:
    settings = get_settings()
    url = settings.qdrant.url.rstrip("/")
    collection = settings.qdrant.collection

    console.print(f"[bold]Esperando a Qdrant en[/bold] [cyan]{url}[/cyan] ...")
    try:
        _wait_for_qdrant(url)
    except Exception as e:
        console.print(f"[red]✗[/red] Qdrant no respondió en 60s: {e}")
        return 1
    console.print("[green]✓[/green] Qdrant responde.")

    if _collection_exists(url, collection):
        console.print(
            f"[yellow]→[/yellow] Colección [bold]`{collection}`[/bold] ya existe. Nada que hacer."
        )
        return 0

    console.print(
        f"[bold]Creando colección[/bold] [cyan]`{collection}`[/cyan] "
        f"(denso 768d + sparse) ..."
    )
    try:
        _create_collection(url, collection)
    except Exception as e:
        console.print(f"[red]✗[/red] Falló crear la colección: {e}")
        return 1

    console.print(f"[green]✓[/green] Colección [bold]`{collection}`[/bold] lista.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
