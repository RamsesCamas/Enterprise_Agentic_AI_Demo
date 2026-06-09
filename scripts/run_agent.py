"""
Phase 1 gate: run the hello-agent end-to-end and show the tool-call trace.

Answers the canonical question "¿qué productos están bajo el punto de reorden?"
(overridable as a CLI arg) by letting the model drive the read-only Odoo tools.

Run with:
    uv run python -m scripts.run_agent
    uv run python -m scripts.run_agent "¿cuánto stock hay de INV-003?"
"""

from __future__ import annotations

import sys

# Tracing MUST be initialized before importing openai/agent code so
# OpenInference patches the SDK. See ops/observability.py.
from ops.observability import init_tracing, trace_url

init_tracing("inventory-agent")

from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402

from agent.hello_agent import run_agent  # noqa: E402


console = Console()

DEFAULT_QUESTION = "¿Qué productos están bajo el punto de reorden?"


def main() -> int:
    question = " ".join(sys.argv[1:]).strip() or DEFAULT_QUESTION
    console.print(f"[bold]Pregunta:[/bold] [cyan]{question}[/cyan]\n")

    try:
        result = run_agent(question)
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]✗[/red] El agente falló: {e}")
        return 1

    console.print(
        Panel(
            result.answer or "[dim](sin respuesta)[/dim]",
            title="Respuesta del agente",
            border_style="green",
        )
    )
    tools = ", ".join(result.tool_calls_made) or "(ninguna)"
    console.print(
        f"[dim]Herramientas usadas:[/dim] {tools}  "
        f"[dim]· iteraciones:[/dim] {result.iterations}"
    )
    console.print(
        f"\n[bold]Trace en Phoenix:[/bold] {trace_url()}/projects "
        f"→ proyecto [cyan]inventory-agent[/cyan]"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
