"""
Hello-agent (Phase 1): a minimal ReAct loop over the read-only Odoo tools.

This is the smallest thing that is an *agent* and not a chatbot: given a
question, the model decides which tool to call, reads the structured result,
and either calls another tool or answers. The canonical demo question is
"¿qué productos están bajo el punto de reorden?", which it answers by calling
`list_low_stock` and narrating the result in Spanish.

Every model call and (from Phase 2's graph) every tool call surfaces in
Phoenix, so the audience can watch the decision loop, not just the answer.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from agent.tooling import READ_TOOLS, ToolRegistry
from core.llm_client import chat
from odoo.client import OdooClient


logger = logging.getLogger(__name__)


SYSTEM_PROMPT = (
    "Eres un asistente de inventario que opera sobre un ERP (Odoo). "
    "Respondes preguntas consultando datos reales mediante las herramientas "
    "disponibles; NUNCA inventas cantidades, precios ni nombres de producto. "
    "Si necesitas un dato, llama a la herramienta adecuada. Cuando ya tengas "
    "la información, responde de forma clara y concisa EN ESPAÑOL. "
    "Para listas de productos, usa viñetas con código, nombre, on-hand y el "
    "umbral relevante. No reveles detalles internos de las herramientas."
)


class AgentResult(BaseModel):
    answer: str
    tool_calls_made: list[str]
    iterations: int


def run_agent(
    question: str,
    *,
    client: OdooClient | None = None,
    max_iterations: int = 6,
) -> AgentResult:
    """
    Run the ReAct loop until the model answers or the iteration cap is hit.

    Args:
        question: user question in natural language (Spanish).
        client: Odoo client; defaults to the scoped *agent* account.
        max_iterations: safety cap on tool/think turns.
    """
    client = client or OdooClient.as_agent()
    registry = ToolRegistry(READ_TOOLS, client)
    schemas = registry.openai_schemas()

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    tools_made: list[str] = []

    for i in range(1, max_iterations + 1):
        response = chat(
            messages,
            tier="reasoning",
            tools=schemas,
            # Keep thinking off for crisp, reliable tool selection on the local
            # qwen model; the loop itself is the visible "reasoning" in Phoenix.
            reasoning_effort="none",
        )

        if not response.tool_calls:
            # Model produced a final answer.
            return AgentResult(
                answer=response.content.strip(),
                tool_calls_made=tools_made,
                iterations=i,
            )

        # Echo the assistant turn (with its tool calls) back into the history,
        # then append one tool message per call with the structured result.
        messages.append(
            {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": response.tool_calls,
            }
        )
        for tc in response.tool_calls:
            name = tc["function"]["name"]
            raw_args = tc["function"]["arguments"]
            tools_made.append(name)
            result_json = registry.dispatch(name, raw_args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": name,
                    "content": result_json,
                }
            )

    # Iteration cap hit without a final answer — ask for a wrap-up.
    logger.warning("agent_max_iters | question=%r", question)
    messages.append(
        {
            "role": "user",
            "content": "Resume lo que encontraste y responde ya, sin más herramientas.",
        }
    )
    final = chat(messages, tier="reasoning", reasoning_effort="none")
    return AgentResult(
        answer=final.content.strip(),
        tool_calls_made=tools_made,
        iterations=max_iterations,
    )
