"""
Tool registry bridging Pydantic-typed functions to OpenAI tool-calling.

Each `ToolSpec` couples a human/agent-facing name + description with:
  - a Pydantic *args* model (its JSON schema becomes the function `parameters`),
  - a callable `(OdooClient, args_model) -> BaseModel` implementation.

`openai_schema()` emits the exact `{"type": "function", ...}` shape the OpenAI
SDK (and Ollama) expects. `dispatch()` validates raw JSON arguments into the
args model, runs the tool, and returns the result as a JSON string for the
tool message — structured the whole way, no regex, no hand-parsing.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from odoo.client import OdooClient
from odoo import tools as t


logger = logging.getLogger(__name__)


class ToolSpec(BaseModel):
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[[OdooClient, BaseModel], BaseModel]

    model_config = {"arbitrary_types_allowed": True}

    def openai_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        # OpenAI/Ollama want a plain object schema; strip the Pydantic title.
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


# Read-only tools available to the hello-agent (Phase 1). The destructive
# create_purchase_order tool is added in Phase 3, behind a HITL gate.
READ_TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="query_stock",
        description=(
            "Devuelve las unidades disponibles (on-hand) de un producto, "
            "identificado por su código (p.ej. 'INV-001') o un fragmento del nombre."
        ),
        args_model=t.QueryStockArgs,
        func=t.query_stock,  # type: ignore[arg-type]
    ),
    ToolSpec(
        name="get_product",
        description=(
            "Ficha completa de un producto por código exacto: precios, costo, "
            "on-hand y umbrales de reorden (mínimo/máximo)."
        ),
        args_model=t.GetProductArgs,
        func=t.get_product,  # type: ignore[arg-type]
    ),
    ToolSpec(
        name="aggregate_inventory",
        description=(
            "Totales del catálogo: número de productos, unidades on-hand y "
            "valor de inventario a costo. Sin argumentos."
        ),
        args_model=t.AggregateInventoryArgs,
        func=t.aggregate_inventory,  # type: ignore[arg-type]
    ),
    ToolSpec(
        name="list_low_stock",
        description=(
            "Lista los productos cuyo on-hand está por debajo de su punto de "
            "reorden (mínimo). Úsala para '¿qué productos están bajo el punto "
            "de reorden?'. Sin argumentos."
        ),
        args_model=t.ListLowStockArgs,
        func=t.list_low_stock,  # type: ignore[arg-type]
    ),
]


class ToolRegistry:
    """Lookup + dispatch over a set of ToolSpecs, bound to one Odoo client."""

    def __init__(self, specs: list[ToolSpec], client: OdooClient) -> None:
        self._by_name = {s.name: s for s in specs}
        self._client = client

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [s.openai_schema() for s in self._by_name.values()]

    def dispatch(self, name: str, raw_arguments: str) -> str:
        """
        Validate raw JSON args → run tool → return JSON result string.

        Errors are returned (not raised) as a JSON `{"error": ...}` payload so
        the model can read the failure and recover on the next turn — the
        agentic "iterate after error" behavior the masterclass highlights.
        """
        spec = self._by_name.get(name)
        if spec is None:
            return json.dumps({"error": f"herramienta desconocida: {name}"})

        try:
            parsed = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as e:
            return json.dumps({"error": f"argumentos JSON inválidos: {e}"})

        try:
            args = spec.args_model.model_validate(parsed)
        except Exception as e:  # noqa: BLE001 - report validation back to model
            return json.dumps({"error": f"argumentos inválidos: {e}"})

        try:
            result: BaseModel = spec.func(self._client, args)
        except Exception as e:  # noqa: BLE001 - surface tool failure to model
            logger.warning("tool_error | tool=%s | %s", name, e)
            return json.dumps({"error": str(e)}, ensure_ascii=False)

        logger.info("tool_ok | tool=%s", name)
        return result.model_dump_json()
