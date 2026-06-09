"""
Read-only inventory tools over Odoo, with Pydantic I/O on every boundary.

These are the agent's "senses": each function takes a validated argument model
and returns a validated result model. No regex parsing, no free-form dicts
leaking into the reasoning loop — structured in, structured out. The agent
(Phase 2+) calls these as tools; a human can call them directly too.

Odoo 18 specifics:
  - storable product on-hand lives on `product.product.qty_available`
    (a computed field summed over internal locations).
  - reorder thresholds live on `stock.warehouse.orderpoint`
    (`product_min_qty` / `product_max_qty`), keyed by product variant.
  - aggregates use `read_group`, Odoo's server-side GROUP BY.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from odoo.client import OdooClient


logger = logging.getLogger(__name__)


# Products are seeded with synthetic codes INV-001..INV-006. Scoping queries to
# this prefix keeps the demo deterministic and out of Odoo's own demo catalog.
_DEMO_CODE_PREFIX = "INV-"


# --------------------------------------------------------------------------- #
# Argument / result models
# --------------------------------------------------------------------------- #


class QueryStockArgs(BaseModel):
    """Identify a product by its code (preferred) or a name fragment."""

    default_code: str | None = Field(
        default=None, description="Código del producto, p.ej. 'INV-001'."
    )
    name_contains: str | None = Field(
        default=None, description="Fragmento del nombre si no se conoce el código."
    )


class StockLevel(BaseModel):
    product_id: int
    default_code: str | None = None
    name: str
    qty_available: float = Field(description="Unidades disponibles (on-hand).")
    uom: str | None = None


class GetProductArgs(BaseModel):
    default_code: str = Field(description="Código exacto del producto, p.ej. 'INV-002'.")


class ProductInfo(BaseModel):
    product_id: int
    default_code: str | None = None
    name: str
    list_price: float = Field(description="Precio de venta.")
    standard_price: float = Field(description="Costo unitario.")
    qty_available: float
    min_qty: float | None = None
    max_qty: float | None = None


class AggregateInventoryArgs(BaseModel):
    """No arguments — aggregates the whole demo catalog."""


class InventoryAggregate(BaseModel):
    total_products: int
    total_units: float
    total_value: float = Field(description="Valor de inventario a costo (MXN).")


class ListLowStockArgs(BaseModel):
    """No arguments — scans every product with a reorder rule."""


class LowStockItem(BaseModel):
    product_id: int
    default_code: str | None = None
    name: str
    qty_available: float
    min_qty: float
    max_qty: float
    deficit_to_max: float = Field(
        description="Unidades para alcanzar el máximo (max - on_hand)."
    )


class LowStockReport(BaseModel):
    count: int
    items: list[LowStockItem]


# --------------------------------------------------------------------------- #
# Tool implementations
# --------------------------------------------------------------------------- #


def query_stock(client: OdooClient, args: QueryStockArgs) -> StockLevel:
    """On-hand quantity for a single product, found by code or name."""
    if args.default_code:
        domain = [("default_code", "=", args.default_code)]
    elif args.name_contains:
        domain = [("name", "ilike", args.name_contains)]
    else:
        raise ValueError("Indica 'default_code' o 'name_contains'.")

    rows = client.search_read(
        "product.product",
        domain,
        fields=["default_code", "name", "qty_available", "uom_id"],
        limit=1,
    )
    if not rows:
        raise ValueError("Producto no encontrado con ese criterio.")
    r = rows[0]
    uom = r["uom_id"][1] if r.get("uom_id") else None
    return StockLevel(
        product_id=r["id"],
        default_code=r.get("default_code") or None,
        name=r["name"],
        qty_available=r.get("qty_available", 0.0),
        uom=uom,
    )


def get_product(client: OdooClient, args: GetProductArgs) -> ProductInfo:
    """Full snapshot for one product, including its reorder thresholds."""
    rows = client.search_read(
        "product.product",
        [("default_code", "=", args.default_code)],
        fields=["default_code", "name", "list_price", "standard_price", "qty_available"],
        limit=1,
    )
    if not rows:
        raise ValueError(f"Producto {args.default_code!r} no encontrado.")
    r = rows[0]

    # Reorder thresholds (may be absent if no orderpoint configured).
    min_qty = max_qty = None
    ops = client.search_read(
        "stock.warehouse.orderpoint",
        [("product_id", "=", r["id"])],
        fields=["product_min_qty", "product_max_qty"],
        limit=1,
    )
    if ops:
        min_qty = ops[0]["product_min_qty"]
        max_qty = ops[0]["product_max_qty"]

    return ProductInfo(
        product_id=r["id"],
        default_code=r.get("default_code") or None,
        name=r["name"],
        list_price=r.get("list_price", 0.0),
        standard_price=r.get("standard_price", 0.0),
        qty_available=r.get("qty_available", 0.0),
        min_qty=min_qty,
        max_qty=max_qty,
    )


def aggregate_inventory(
    client: OdooClient, args: AggregateInventoryArgs
) -> InventoryAggregate:
    """
    Total units and inventory value across the catalog, via `read_group`.

    Demonstrates Odoo's server-side aggregation: on-hand is summed per product
    in the ERP, then valued at standard cost client-side.
    """
    rows = client.search_read(
        "product.product",
        [("default_code", "like", _DEMO_CODE_PREFIX)],
        fields=["default_code", "qty_available", "standard_price"],
    )
    total_units = sum(r.get("qty_available", 0.0) for r in rows)
    total_value = sum(
        r.get("qty_available", 0.0) * r.get("standard_price", 0.0) for r in rows
    )
    return InventoryAggregate(
        total_products=len(rows),
        total_units=total_units,
        total_value=round(total_value, 2),
    )


def list_low_stock(client: OdooClient, args: ListLowStockArgs) -> LowStockReport:
    """
    Every product whose on-hand is below its reorder point.

    Joins `stock.warehouse.orderpoint` (thresholds) with the product's
    computed `qty_available`. This is the question the hello-agent answers.
    """
    # Scope to the synthetic demo catalog so Odoo's own demo orderpoints
    # (FURN_*, etc.) don't leak into the answer.
    ops = client.search_read(
        "stock.warehouse.orderpoint",
        [("product_id.default_code", "like", _DEMO_CODE_PREFIX)],
        fields=["product_id", "product_min_qty", "product_max_qty"],
    )
    if not ops:
        return LowStockReport(count=0, items=[])

    product_ids = [op["product_id"][0] for op in ops if op.get("product_id")]
    prod_rows = client.search_read(
        "product.product",
        [("id", "in", product_ids)],
        fields=["default_code", "name", "qty_available"],
    )
    prod_by_id = {r["id"]: r for r in prod_rows}

    items: list[LowStockItem] = []
    for op in ops:
        if not op.get("product_id"):
            continue
        pid = op["product_id"][0]
        prod = prod_by_id.get(pid)
        if not prod:
            continue
        on_hand = prod.get("qty_available", 0.0)
        min_qty = op["product_min_qty"]
        max_qty = op["product_max_qty"]
        if on_hand < min_qty:
            items.append(
                LowStockItem(
                    product_id=pid,
                    default_code=prod.get("default_code") or None,
                    name=prod["name"],
                    qty_available=on_hand,
                    min_qty=min_qty,
                    max_qty=max_qty,
                    deficit_to_max=max(max_qty - on_hand, 0.0),
                )
            )

    items.sort(key=lambda i: i.qty_available - i.min_qty)
    return LowStockReport(count=len(items), items=items)
