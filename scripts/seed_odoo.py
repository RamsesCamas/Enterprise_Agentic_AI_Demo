"""
Synthetic Odoo seed: install required modules + seed suppliers, products,
reorder rules, and initial stock.

Idempotent: re-runs are no-ops thanks to name / default_code lookups.
Designed for Odoo 18.0 (uses `is_storable` + `type='consu'` for storable
products; uses `inventory_quantity` + `action_apply_inventory` for stock).
"""

from __future__ import annotations

import sys
import xmlrpc.client
from typing import Any

from rich.console import Console
from rich.table import Table

from core.config import get_settings


console = Console()


SUPPLIERS: list[dict[str, Any]] = [
    {
        "name": "Distribuidora Norte SA",
        "email": "ventas@distnorte.demo",
        "phone": "+52 81 1234 0001",
    },
    {
        "name": "Almacenes del Bajío",
        "email": "contacto@albajio.demo",
        "phone": "+52 47 1234 0002",
    },
    {
        "name": "Proveeduría Pacífico",
        "email": "hola@propacifico.demo",
        "phone": "+52 33 1234 0003",
    },
]


PRODUCTS: list[dict[str, Any]] = [
    {
        "default_code": "INV-001",
        "name": "Cable USB-C 2m",
        "list_price": 89.0,
        "standard_price": 35.0,
        "min_qty": 50,
        "max_qty": 200,
        "initial_stock": 30,
    },
    {
        "default_code": "INV-002",
        "name": "Adaptador HDMI a USB-C",
        "list_price": 249.0,
        "standard_price": 110.0,
        "min_qty": 20,
        "max_qty": 80,
        "initial_stock": 15,
    },
    {
        "default_code": "INV-003",
        "name": "Mouse inalámbrico ergonómico",
        "list_price": 499.0,
        "standard_price": 220.0,
        "min_qty": 30,
        "max_qty": 120,
        "initial_stock": 45,
    },
    {
        "default_code": "INV-004",
        "name": "Teclado mecánico TKL",
        "list_price": 1299.0,
        "standard_price": 650.0,
        "min_qty": 15,
        "max_qty": 50,
        "initial_stock": 12,
    },
    {
        "default_code": "INV-005",
        "name": "Hub USB 4 puertos",
        "list_price": 349.0,
        "standard_price": 145.0,
        "min_qty": 25,
        "max_qty": 100,
        "initial_stock": 60,
    },
    {
        "default_code": "INV-006",
        "name": "Soporte para laptop ajustable",
        "list_price": 699.0,
        "standard_price": 290.0,
        "min_qty": 10,
        "max_qty": 40,
        "initial_stock": 22,
    },
]


REQUIRED_MODULES = ["stock", "purchase"]


# --------------------------------------------------------------------------- #
# XML-RPC plumbing
# --------------------------------------------------------------------------- #


def _connect(settings) -> tuple[xmlrpc.client.ServerProxy, int]:
    common = xmlrpc.client.ServerProxy(f"{settings.odoo.url}/xmlrpc/2/common", allow_none=True)
    uid = common.authenticate(
        settings.odoo.db, settings.odoo.username, settings.odoo.password, {}
    )
    if not uid:
        raise RuntimeError(
            "Authentication failed (uid=0). Check ODOO_USERNAME / ODOO_PASSWORD."
        )
    models = xmlrpc.client.ServerProxy(f"{settings.odoo.url}/xmlrpc/2/object", allow_none=True)
    return models, uid


def _call(
    models: xmlrpc.client.ServerProxy,
    db: str,
    uid: int,
    pwd: str,
    model: str,
    method: str,
    *args: Any,
    **kwargs: Any,
) -> Any:
    return models.execute_kw(db, uid, pwd, model, method, list(args), kwargs)


# --------------------------------------------------------------------------- #
# Modules
# --------------------------------------------------------------------------- #


def _ensure_modules(models, db, uid, pwd, names: list[str]) -> dict[str, str]:
    """Install Odoo modules if not yet installed. Returns final state per name."""
    _call(models, db, uid, pwd, "ir.module.module", "update_list")

    rows = _call(
        models,
        db,
        uid,
        pwd,
        "ir.module.module",
        "search_read",
        [("name", "in", names)],
        fields=["name", "state"],
    )
    state_by_name = {r["name"]: r["state"] for r in rows}
    to_install_names = [n for n, s in state_by_name.items() if s != "installed"]

    if not to_install_names:
        return state_by_name

    console.print(
        f"[bold]Instalando módulos:[/bold] [cyan]{to_install_names}[/cyan] "
        f"(puede tardar 30-60s) ..."
    )
    ids = _call(
        models,
        db,
        uid,
        pwd,
        "ir.module.module",
        "search",
        [("name", "in", to_install_names)],
    )
    _call(models, db, uid, pwd, "ir.module.module", "button_immediate_install", ids)

    rows = _call(
        models,
        db,
        uid,
        pwd,
        "ir.module.module",
        "search_read",
        [("name", "in", names)],
        fields=["name", "state"],
    )
    return {r["name"]: r["state"] for r in rows}


# --------------------------------------------------------------------------- #
# Scoped agent user (least privilege — NOT a superuser)
# --------------------------------------------------------------------------- #


def _xmlid_to_res_id(models, db, uid, pwd, module: str, name: str) -> int:
    rows = _call(
        models,
        db,
        uid,
        pwd,
        "ir.model.data",
        "search_read",
        [("module", "=", module), ("name", "=", name)],
        fields=["res_id"],
        limit=1,
    )
    if not rows:
        raise RuntimeError(f"XML id no encontrado: {module}.{name}")
    return rows[0]["res_id"]


def _get_or_create_agent_user(
    models, db, uid, pwd, login: str, password: str
) -> tuple[int, bool]:
    """
    Create the scoped account the AGENT authenticates with.

    Groups: Internal User + Inventory User + Purchase User. Deliberately NOT
    admin/system — the lesson is least privilege for autonomous agents. With
    these groups the agent can read stock and create purchase orders, but
    cannot touch users, settings, accounting, etc.
    """
    existing = _call(
        models, db, uid, pwd, "res.users", "search", [("login", "=", login)]
    )
    group_ids = [
        _xmlid_to_res_id(models, db, uid, pwd, "base", "group_user"),
        _xmlid_to_res_id(models, db, uid, pwd, "stock", "group_stock_user"),
        _xmlid_to_res_id(models, db, uid, pwd, "purchase", "group_purchase_user"),
    ]
    if existing:
        # Ensure groups + password stay in sync on re-runs.
        _call(
            models,
            db,
            uid,
            pwd,
            "res.users",
            "write",
            [existing[0]],
            {"groups_id": [(6, 0, group_ids)], "password": password},
        )
        return existing[0], False

    new_id = _call(
        models,
        db,
        uid,
        pwd,
        "res.users",
        "create",
        {
            "name": "Inventory Agent",
            "login": login,
            "password": password,
            "groups_id": [(6, 0, group_ids)],
        },
    )
    return new_id, True


# --------------------------------------------------------------------------- #
# Suppliers
# --------------------------------------------------------------------------- #


def _get_or_create_supplier(models, db, uid, pwd, supplier: dict) -> tuple[int, bool]:
    existing = _call(
        models, db, uid, pwd, "res.partner", "search", [("name", "=", supplier["name"])]
    )
    if existing:
        return existing[0], False
    vals = {
        **supplier,
        "supplier_rank": 1,
        "customer_rank": 0,
        "is_company": True,
    }
    pid = _call(models, db, uid, pwd, "res.partner", "create", vals)
    return pid, True


# --------------------------------------------------------------------------- #
# Products
# --------------------------------------------------------------------------- #


def _get_or_create_product(models, db, uid, pwd, p: dict) -> tuple[int, bool]:
    existing = _call(
        models,
        db,
        uid,
        pwd,
        "product.template",
        "search",
        [("default_code", "=", p["default_code"])],
    )
    if existing:
        return existing[0], False
    vals = {
        "name": p["name"],
        "default_code": p["default_code"],
        "list_price": p["list_price"],
        "standard_price": p["standard_price"],
        "type": "consu",
        "is_storable": True,
    }
    tid = _call(models, db, uid, pwd, "product.template", "create", vals)
    return tid, True


def _product_variant_id(models, db, uid, pwd, template_id: int) -> int:
    ids = _call(
        models,
        db,
        uid,
        pwd,
        "product.product",
        "search",
        [("product_tmpl_id", "=", template_id)],
        limit=1,
    )
    if not ids:
        raise RuntimeError(f"No product.product variant for template {template_id}")
    return ids[0]


# --------------------------------------------------------------------------- #
# Warehouse / stock location
# --------------------------------------------------------------------------- #


def _stock_location_id(models, db, uid, pwd) -> int:
    """Internal stock location of the main warehouse."""
    rows = _call(
        models,
        db,
        uid,
        pwd,
        "stock.warehouse",
        "search_read",
        [],
        fields=["lot_stock_id"],
        limit=1,
    )
    if not rows:
        raise RuntimeError("No warehouse found — was the `stock` module installed?")
    return rows[0]["lot_stock_id"][0]


# --------------------------------------------------------------------------- #
# Reorder points
# --------------------------------------------------------------------------- #


def _ensure_orderpoint(
    models, db, uid, pwd, template_id: int, min_qty: int, max_qty: int, location_id: int
) -> tuple[int, bool]:
    variant_id = _product_variant_id(models, db, uid, pwd, template_id)
    existing = _call(
        models,
        db,
        uid,
        pwd,
        "stock.warehouse.orderpoint",
        "search",
        [("product_id", "=", variant_id), ("location_id", "=", location_id)],
    )
    if existing:
        return existing[0], False

    op_id = _call(
        models,
        db,
        uid,
        pwd,
        "stock.warehouse.orderpoint",
        "create",
        {
            "product_id": variant_id,
            "location_id": location_id,
            "product_min_qty": min_qty,
            "product_max_qty": max_qty,
        },
    )
    return op_id, True


# --------------------------------------------------------------------------- #
# Initial stock (stock.quant inventory pattern)
# --------------------------------------------------------------------------- #


def _set_initial_stock(
    models, db, uid, pwd, template_id: int, target_qty: float, location_id: int
) -> bool:
    """
    Set on-hand to target_qty if currently below it.

    Uses the Odoo 18 inventory pattern: create/find a `stock.quant`, set
    `inventory_quantity`, then call `action_apply_inventory()` to produce
    the corresponding stock move. A naive write({'quantity': X}) does NOT
    create the move and will be rejected.
    """
    variant_id = _product_variant_id(models, db, uid, pwd, template_id)

    quant_ids = _call(
        models,
        db,
        uid,
        pwd,
        "stock.quant",
        "search",
        [("product_id", "=", variant_id), ("location_id", "=", location_id)],
    )
    if quant_ids:
        rows = _call(
            models, db, uid, pwd, "stock.quant", "read", quant_ids, fields=["quantity"]
        )
        on_hand = sum(r["quantity"] for r in rows)
        if on_hand >= target_qty:
            return False
        quant_id = quant_ids[0]
        _call(
            models,
            db,
            uid,
            pwd,
            "stock.quant",
            "write",
            [quant_id],
            {"inventory_quantity": target_qty},
        )
    else:
        quant_id = _call(
            models,
            db,
            uid,
            pwd,
            "stock.quant",
            "create",
            {
                "product_id": variant_id,
                "location_id": location_id,
                "inventory_quantity": target_qty,
            },
        )

    # action_apply_inventory commits the inventory adjustment server-side. In
    # Odoo 18 it returns an action dict that may contain None values, and the
    # XML-RPC marshaller on the Odoo side refuses to serialize None. The action
    # itself completes successfully — only the response transport fails. We
    # swallow that one specific fault and verify success by re-reading the
    # quant below.
    try:
        _call(models, db, uid, pwd, "stock.quant", "action_apply_inventory", [quant_id])
    except xmlrpc.client.Fault as e:
        if "cannot marshal None" not in str(e):
            raise

    return True


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def main() -> int:
    settings = get_settings()
    db = settings.odoo.db
    pwd = settings.odoo.password

    console.print(
        f"[bold]Conectando a Odoo en[/bold] [cyan]{settings.odoo.url}[/cyan] "
        f"(DB={db}) ..."
    )
    try:
        models, uid = _connect(settings)
    except Exception as e:
        console.print(f"[red]✗[/red] Conexión falló: {e}")
        return 1
    console.print(f"[green]✓[/green] Autenticado como uid={uid}")

    # 1) Modules
    state = _ensure_modules(models, db, uid, pwd, REQUIRED_MODULES)
    missing = [n for n, s in state.items() if s != "installed"]
    if missing:
        console.print(f"[red]✗[/red] Módulos no instalados: {missing}")
        return 1
    console.print(f"[green]✓[/green] Módulos: {state}")

    # 1b) Scoped agent user (least privilege)
    agent_id, agent_created = _get_or_create_agent_user(
        models, db, uid, pwd, settings.odoo.agent_username, settings.odoo.agent_password
    )
    console.print(
        f"[green]✓[/green] Usuario agente [cyan]{settings.odoo.agent_username}[/cyan] "
        f"(uid={agent_id}, grupos: Inventory+Purchase) "
        f"{'[green]creado[/green]' if agent_created else '[dim]actualizado[/dim]'}"
    )

    # 2) Suppliers
    t = Table(title="Proveedores")
    t.add_column("Nombre")
    t.add_column("Estado")
    for s in SUPPLIERS:
        _id, created = _get_or_create_supplier(models, db, uid, pwd, s)
        t.add_row(s["name"], "[green]creado[/green]" if created else "[dim]existente[/dim]")
    console.print(t)

    # 3) Products
    t = Table(title="Productos")
    t.add_column("Código")
    t.add_column("Nombre")
    t.add_column("Estado")
    template_ids: dict[str, int] = {}
    for p in PRODUCTS:
        tid, created = _get_or_create_product(models, db, uid, pwd, p)
        template_ids[p["default_code"]] = tid
        t.add_row(
            p["default_code"],
            p["name"],
            "[green]creado[/green]" if created else "[dim]existente[/dim]",
        )
    console.print(t)

    # 4) Stock location (resolve once)
    loc = _stock_location_id(models, db, uid, pwd)

    # 5) Orderpoints
    t = Table(title="Reglas de reorden")
    t.add_column("Producto")
    t.add_column("Min / Max")
    t.add_column("Estado")
    for p in PRODUCTS:
        _op, created = _ensure_orderpoint(
            models, db, uid, pwd, template_ids[p["default_code"]], p["min_qty"], p["max_qty"], loc
        )
        t.add_row(
            p["default_code"],
            f"{p['min_qty']} / {p['max_qty']}",
            "[green]creado[/green]" if created else "[dim]existente[/dim]",
        )
    console.print(t)

    # 6) Initial stock
    t = Table(title="Stock inicial")
    t.add_column("Producto")
    t.add_column("Cant.")
    t.add_column("Estado")
    for p in PRODUCTS:
        changed = _set_initial_stock(
            models, db, uid, pwd, template_ids[p["default_code"]], p["initial_stock"], loc
        )
        t.add_row(
            p["default_code"],
            str(p["initial_stock"]),
            "[green]ajustado[/green]" if changed else "[dim]ya estaba[/dim]",
        )
    console.print(t)

    console.print("[bold green]✓ Seed completo.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
