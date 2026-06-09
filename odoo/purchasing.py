"""
Purchase-order logic, split into two deliberately separate steps:

  1. `build_proposal`  — READ-ONLY. Resolves supplier + products, fills prices,
     computes totals, flags manager-approval. Produces a `ProposedAction`. The
     agent calls this; nothing is written to Odoo.
  2. `create_purchase_order` — the DESTRUCTIVE write. Creates `purchase.order`
     + lines in Odoo. Only the `execute` graph node calls this, and only AFTER
     a human approves. This separation is the whole HITL lesson.

Pydantic models on every boundary so proposals serialize cleanly into the
agent state and into Phoenix traces.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from core.config import get_settings
from odoo.client import OdooClient


logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class POLineInput(BaseModel):
    default_code: str = Field(description="Código del producto, p.ej. 'INV-001'.")
    quantity: float = Field(gt=0, description="Unidades a pedir (> 0).")
    unit_price: float | None = Field(
        default=None, description="Precio unitario; si se omite usa el costo estándar."
    )


class POLineResolved(BaseModel):
    product_id: int
    default_code: str
    name: str
    quantity: float
    unit_price: float
    subtotal: float


class ProposedAction(BaseModel):
    """A purchase order the agent proposes — pending human approval."""

    supplier_id: int
    supplier_name: str
    lines: list[POLineResolved]
    total_amount: float
    currency: str = "MXN"
    requires_manager: bool = Field(
        description="True si el monto supera el umbral de aprobación gerencial."
    )


class CreatePOResult(BaseModel):
    po_id: int
    po_name: str
    supplier_name: str
    total_amount: float
    state: str


# --------------------------------------------------------------------------- #
# Step 1 — build proposal (READ-ONLY)
# --------------------------------------------------------------------------- #


def _resolve_supplier(client: OdooClient, supplier_name: str) -> tuple[int, str]:
    rows = client.search_read(
        "res.partner",
        ["&", ("supplier_rank", ">", 0), ("name", "ilike", supplier_name)],
        fields=["name"],
        limit=1,
    )
    if not rows:
        raise ValueError(
            f"Proveedor {supplier_name!r} no encontrado entre los proveedores "
            f"aprobados. Usa search_policies para ver el catálogo."
        )
    return rows[0]["id"], rows[0]["name"]


def build_proposal(
    client: OdooClient, supplier_name: str, lines: list[POLineInput]
) -> ProposedAction:
    """Resolve + price a proposed PO without writing anything to Odoo."""
    if not lines:
        raise ValueError("La propuesta no tiene líneas.")

    supplier_id, supplier_real_name = _resolve_supplier(client, supplier_name)

    resolved: list[POLineResolved] = []
    for line in lines:
        prod = client.search_read(
            "product.product",
            [("default_code", "=", line.default_code)],
            fields=["name", "standard_price"],
            limit=1,
        )
        if not prod:
            raise ValueError(f"Producto {line.default_code!r} no encontrado.")
        p = prod[0]
        unit_price = line.unit_price if line.unit_price is not None else p["standard_price"]
        subtotal = round(line.quantity * unit_price, 2)
        resolved.append(
            POLineResolved(
                product_id=p["id"],
                default_code=line.default_code,
                name=p["name"],
                quantity=line.quantity,
                unit_price=unit_price,
                subtotal=subtotal,
            )
        )

    total = round(sum(l.subtotal for l in resolved), 2)
    threshold = get_settings().policy.approval_threshold_mxn
    return ProposedAction(
        supplier_id=supplier_id,
        supplier_name=supplier_real_name,
        lines=resolved,
        total_amount=total,
        requires_manager=total > threshold,
    )


# --------------------------------------------------------------------------- #
# Step 2 — execute (DESTRUCTIVE write)
# --------------------------------------------------------------------------- #


def create_purchase_order(client: OdooClient, proposal: ProposedAction) -> CreatePOResult:
    """
    Create the purchase.order in Odoo. DESTRUCTIVE — call only after approval.
    """
    order_lines = [
        (
            0,
            0,
            {
                "product_id": line.product_id,
                "product_qty": line.quantity,
                "price_unit": line.unit_price,
            },
        )
        for line in proposal.lines
    ]
    po_id = client.execute_kw(
        "purchase.order",
        "create",
        [{"partner_id": proposal.supplier_id, "order_line": order_lines}],
    )
    rows = client.execute_kw(
        "purchase.order",
        "read",
        [[po_id]],
        {"fields": ["name", "amount_total", "state"]},
    )
    r = rows[0]
    logger.info("po_created | id=%s | name=%s | total=%s", po_id, r["name"], r["amount_total"])
    return CreatePOResult(
        po_id=po_id,
        po_name=r["name"],
        supplier_name=proposal.supplier_name,
        total_amount=r["amount_total"],
        state=r["state"],
    )
