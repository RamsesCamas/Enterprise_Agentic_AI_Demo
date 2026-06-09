"""
Phase 0 gate: end-to-end LLM call against Ollama via the OpenAI SDK,
with Phoenix tracing enabled.

Verifies three things at once:
  1. Ollama is reachable and the reasoning model loads.
  2. core.llm_client wires the OpenAI SDK to the right base URL + model.
  3. OpenInference instruments the SDK so the call appears in Phoenix UI
     under the project `inventory-agent`.

Run with:  uv run python -m scripts.ping_llm
"""

from __future__ import annotations

import sys

# Tracing MUST be initialized BEFORE importing openai/langchain — otherwise
# OpenInference's monkey-patches don't take effect on the SDK module.
from ops.observability import init_tracing, trace_url

init_tracing("inventory-agent")

# Safe to import the rest now.
from rich.console import Console  # noqa: E402

from core.config import get_settings  # noqa: E402
from core.llm_client import chat  # noqa: E402


console = Console()


def main() -> int:
    settings = get_settings()
    model = settings.openai.model_reasoning
    base = settings.openai.base_url

    console.print(
        f"[bold]Llamando al modelo de reasoning[/bold] "
        f"([cyan]{model}[/cyan]) en [dim]{base}[/dim] ..."
    )

    try:
        response = chat(
            [
                {
                    "role": "system",
                    "content": (
                        "Eres un asistente de inventario. Responde breve y en español, "
                        "en una sola frase."
                    ),
                },
                {
                    "role": "user",
                    "content": "¿Qué es el punto de reorden en gestión de inventarios?",
                },
            ],
            tier="reasoning",
            max_tokens=200,
            # qwen3.5 has `thinking` capability; suppress it for a snappy demo
            # answer. Agentic flows from Phase 2 onwards leave thinking enabled
            # so the trace in Phoenix shows the model's reasoning chain.
            reasoning_effort="none",
        )
    except Exception as e:
        console.print(f"[red]✗[/red] Falló la llamada al modelo: {e}")
        console.print(
            "[yellow]Verifica que Ollama esté corriendo[/yellow] "
            "([dim]curl http://localhost:11434/api/tags[/dim])"
        )
        return 1

    console.print(
        f"[green]✓[/green] Respuesta "
        f"([cyan]{response.usage.latency_ms:.0f} ms[/cyan], "
        f"prompt={response.usage.prompt_tokens}, "
        f"completion={response.usage.completion_tokens}):"
    )
    console.print(f"  [italic]{response.content.strip()[:400]}[/italic]")
    console.print()
    console.print(
        f"[bold]Trace en Phoenix:[/bold] {trace_url()}/projects "
        f"→ proyecto [cyan]inventory-agent[/cyan]"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
