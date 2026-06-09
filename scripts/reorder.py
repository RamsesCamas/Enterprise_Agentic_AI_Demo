"""
Phase 3 gate: human-in-the-loop reordering.

The agent gathers stock + policy, proposes a purchase order, and the graph
PAUSES at the human-review interrupt. The operator approves or rejects in the
terminal; only on approval is the PO written to Odoo.

Run with:
    uv run python -m scripts.reorder
    uv run python -m scripts.reorder "Reabastece INV-004 con su proveedor"
    AUTO=approve uv run python -m scripts.reorder    # non-interactive (demo/CI)
"""

from __future__ import annotations

import os
import sys

from ops.observability import init_tracing, trace_url

init_tracing("inventory-agent")

from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.prompt import Prompt  # noqa: E402
from rich.table import Table  # noqa: E402

from agent.graph import run_with_hitl  # noqa: E402


console = Console()

DEFAULT_REQUEST = (
    "Revisa qué productos están bajo el punto de reorden y propón una orden de "
    "compra para reabastecer el que tenga mayor déficit, con su proveedor "
    "aprobado y respetando el MOQ."
)


def _render_proposal(payload: dict) -> None:
    prop = payload.get("proposal", {})
    table = Table(title="Orden de compra PROPUESTA (pendiente de aprobación)")
    table.add_column("Código")
    table.add_column("Producto")
    table.add_column("Cant.", justify="right")
    table.add_column("P. unit.", justify="right")
    table.add_column("Subtotal", justify="right")
    for ln in prop.get("lines", []):
        table.add_row(
            ln["default_code"], ln["name"], f"{ln['quantity']:g}",
            f"${ln['unit_price']:,.2f}", f"${ln['subtotal']:,.2f}",
        )
    console.print(table)
    flag = " [yellow](requiere aprobación gerencial)[/yellow]" if prop.get("requires_manager") else ""
    console.print(
        f"Proveedor: [cyan]{prop.get('supplier_name')}[/cyan]  ·  "
        f"Total: [bold]${prop.get('total_amount', 0):,.2f} {prop.get('currency','MXN')}[/bold]{flag}"
    )


def _approver(payload: dict) -> str:
    console.print()
    console.print(Panel(payload.get("message", "Revisión requerida"),
                        title="⏸  Human-in-the-loop", border_style="yellow"))
    _render_proposal(payload)

    auto = os.environ.get("AUTO", "").strip().lower()
    if auto in {"approve", "approved", "si", "yes"}:
        console.print("[dim]AUTO=approve → aprobando automáticamente[/dim]")
        return "approved"
    if auto in {"reject", "rejected", "no"}:
        console.print("[dim]AUTO=reject → rechazando automáticamente[/dim]")
        return "rejected"

    choice = Prompt.ask(
        "\n¿Aprobar esta orden de compra?",
        choices=["aprobar", "rechazar"],
        default="rechazar",
    )
    return "approved" if choice == "aprobar" else "rejected"


def main() -> int:
    request = " ".join(sys.argv[1:]).strip() or DEFAULT_REQUEST
    console.print(f"[bold]Instrucción:[/bold] [cyan]{request}[/cyan]\n")

    try:
        out = run_with_hitl(request, _approver)
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]✗[/red] El flujo falló: {e}")
        return 1

    console.print()
    console.print(Panel(out["answer"], title="Resultado", border_style="green"))
    console.print(
        f"\n[bold]Trace en Phoenix:[/bold] {trace_url()}/projects → "
        f"[cyan]inventory-agent[/cyan] (verás human_review como interrupt)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
