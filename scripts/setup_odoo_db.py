"""
Idempotent Odoo DB bootstrap.

Waits for Odoo to be reachable, then creates the `inventory_demo` database
with demo data enabled via /web/database/create. Subsequent runs are no-op.

The seed_odoo.py script installs the `stock` and `purchase` modules on top
of this DB (kept separate to make the responsibility split clean).
"""

from __future__ import annotations

import sys
import xmlrpc.client

import httpx
from rich.console import Console
from tenacity import retry, stop_after_delay, wait_fixed

from core.config import get_settings


console = Console()


@retry(stop=stop_after_delay(120), wait=wait_fixed(2), reraise=True)
def _wait_for_odoo(url: str) -> None:
    response = httpx.get(f"{url}/web/database/manager", timeout=5.0, follow_redirects=True)
    response.raise_for_status()


def _db_exists(url: str, db_name: str) -> bool:
    """Use the XML-RPC db endpoint (no auth needed)."""
    db_proxy = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/db", allow_none=True)
    db_list = db_proxy.list()
    return db_name in db_list


def _create_db(url: str, master_pwd: str, db_name: str, admin_pwd: str) -> None:
    """POST to /web/database/create with demo data enabled."""
    payload = {
        "master_pwd": master_pwd,
        "name": db_name,
        "login": "admin",
        "password": admin_pwd,
        "phone": "",
        "lang": "es_MX",
        "country_code": "mx",
        "demo": "1",  # demo data ON (per spec)
    }
    # DB creation can take 30-60s on first run (modules + demo data installation).
    response = httpx.post(
        f"{url}/web/database/create",
        data=payload,
        timeout=300.0,
        follow_redirects=True,
    )
    response.raise_for_status()


def main() -> int:
    settings = get_settings()
    url = settings.odoo.url.rstrip("/")
    db_name = settings.odoo.db
    master_pwd = settings.odoo.master_password
    admin_pwd = settings.odoo.password

    console.print(f"[bold]Esperando a Odoo en[/bold] [cyan]{url}[/cyan] ...")
    try:
        _wait_for_odoo(url)
    except Exception as e:
        console.print(f"[red]✗[/red] Odoo no respondió en 120s: {e}")
        return 1
    console.print("[green]✓[/green] Odoo responde.")

    if _db_exists(url, db_name):
        console.print(
            f"[yellow]→[/yellow] La DB [bold]`{db_name}`[/bold] ya existe. Nada que hacer."
        )
        return 0

    console.print(
        f"[bold]Creando DB[/bold] [cyan]`{db_name}`[/cyan] [bold]con demo data[/bold] "
        f"(puede tardar 30-60s) ..."
    )
    try:
        _create_db(url, master_pwd, db_name, admin_pwd)
    except Exception as e:
        console.print(f"[red]✗[/red] Falló crear la DB: {e}")
        return 1

    console.print(f"[green]✓[/green] DB [bold]`{db_name}`[/bold] creada.")
    console.print(f"  [dim]Manager:[/dim] {url}/web/database/manager")
    console.print(f"  [dim]Login:[/dim]   admin / {admin_pwd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
