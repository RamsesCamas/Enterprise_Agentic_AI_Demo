"""
Phase 2 gate: run the LangGraph agent end-to-end (Odoo + hybrid RAG).

Default question needs BOTH subsystems: which products are below reorder point
(Odoo) AND the supplier MOQ that governs the reorder quantity (RAG).

Run with:
    uv run python -m scripts.run_graph
    uv run python -m scripts.run_graph "¿Cuál es la política de aprobación de compras?"
"""

from __future__ import annotations

import sys

from ops.observability import init_tracing, trace_url

init_tracing("inventory-agent")

from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402

from agent.graph import run  # noqa: E402


console = Console()

DEFAULT_QUESTION = (
    "¿Qué productos están bajo el punto de reorden y cuál es el pedido mínimo "
    "(MOQ) del proveedor para reabastecerlos?"
)


def main() -> int:
    question = " ".join(sys.argv[1:]).strip() or DEFAULT_QUESTION
    console.print(f"[bold]Pregunta:[/bold] [cyan]{question}[/cyan]\n")

    try:
        answer = run(question)
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]✗[/red] El grafo falló: {e}")
        return 1

    console.print(Panel(answer or "[dim](sin respuesta)[/dim]",
                        title="Respuesta del agente (grafo)", border_style="green"))
    console.print(
        f"\n[bold]Trace en Phoenix:[/bold] {trace_url()}/projects "
        f"→ proyecto [cyan]inventory-agent[/cyan] (verás los nodos intake/reason/tools)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
