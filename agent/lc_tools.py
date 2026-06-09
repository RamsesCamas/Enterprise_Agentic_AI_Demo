"""
LangChain tool wrappers over the typed Odoo + RAG functions.

The graph's reasoning node binds these so the model can call them. Each wrapper
keeps the structured boundary (Pydantic in, JSON out) and closes over a single
scoped Odoo client. Returning JSON strings keeps tool messages readable in
Phoenix traces.
"""

from __future__ import annotations

import json

from langchain_core.tools import StructuredTool

from odoo import tools as t
from odoo.client import OdooClient
from odoo.purchasing import POLineInput
from rag.retriever import search_policies as _search_policies


def build_read_tools(client: OdooClient) -> list[StructuredTool]:
    """Read-only tools: Odoo inventory + hybrid policy RAG."""

    def query_stock(default_code: str | None = None, name_contains: str | None = None) -> str:
        """Unidades on-hand de un producto por código (p.ej. 'INV-001') o nombre."""
        return t.query_stock(
            client, t.QueryStockArgs(default_code=default_code, name_contains=name_contains)
        ).model_dump_json()

    def get_product(default_code: str) -> str:
        """Ficha completa de un producto por código exacto (precios, costo, on-hand, umbrales)."""
        return t.get_product(client, t.GetProductArgs(default_code=default_code)).model_dump_json()

    def aggregate_inventory() -> str:
        """Totales del catálogo: productos, unidades on-hand y valor a costo. Sin argumentos."""
        return t.aggregate_inventory(client, t.AggregateInventoryArgs()).model_dump_json()

    def list_low_stock() -> str:
        """Productos cuyo on-hand está por debajo de su punto de reorden. Sin argumentos."""
        return t.list_low_stock(client, t.ListLowStockArgs()).model_dump_json()

    def search_policies(query: str, top_k: int = 4) -> str:
        """Busca en las políticas/proveedores/MOQ/aprobación (RAG híbrido). Devuelve chunks citables."""
        chunks = _search_policies(query, top_k=top_k)
        return json.dumps([c.model_dump() for c in chunks], ensure_ascii=False)

    return [
        StructuredTool.from_function(query_stock),
        StructuredTool.from_function(get_product),
        StructuredTool.from_function(aggregate_inventory),
        StructuredTool.from_function(list_low_stock),
        StructuredTool.from_function(search_policies),
    ]


def build_propose_tool() -> StructuredTool:
    """
    Schema-only tool the model calls to PROPOSE a purchase order.

    It is intentionally never executed by a ToolNode: the graph intercepts the
    call (`prepare_proposal` node), validates/prices it against Odoo, and routes
    it through the human-review interrupt. This is how a destructive action is
    gated behind HITL — the model can *ask*, only a human can *commit*.
    """

    def propose_purchase_order(supplier_name: str, lines: list[POLineInput]) -> str:
        """Propón una orden de compra a un proveedor APROBADO. NO la ejecuta: la
        propuesta pasa a revisión humana antes de escribirse en el ERP. `lines`
        es una lista de objetos {default_code, quantity, unit_price?}."""
        raise NotImplementedError("interceptado por el grafo (prepare_proposal)")

    return StructuredTool.from_function(propose_purchase_order)
