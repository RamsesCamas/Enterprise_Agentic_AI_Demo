"""
Thin XML-RPC client for Odoo 18 Community.

Wraps the classic two-endpoint XML-RPC protocol (`/xmlrpc/2/common` for auth,
`/xmlrpc/2/object` for ORM calls) behind a small, retrying client. Network and
transient Odoo faults are retried with exponential backoff (tenacity); auth
failures and genuine application errors surface immediately — never silenced.

Two credential profiles:
  - `OdooClient.as_agent()`  → the scoped, non-superuser account the AGENT uses
    for every read/write. This is the lesson: an AI agent operates a real ERP
    with least privilege, not as admin.
  - `OdooClient.as_admin()`  → admin, reserved for privileged setup/seed only.

All ORM access goes through `execute_kw`, mirroring Odoo's own API.
"""

from __future__ import annotations

import logging
import xmlrpc.client
from typing import Any

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.config import get_settings


logger = logging.getLogger(__name__)


# Faults worth retrying: transport-level (socket) and protocol errors. An
# application-level xmlrpc Fault (e.g. AccessError) is NOT retried — it would
# fail identically every time and must surface to the caller.
_TRANSIENT = (
    OSError,
    xmlrpc.client.ProtocolError,
)


class OdooError(RuntimeError):
    """Raised on authentication failure or unrecoverable Odoo errors."""


class OdooClient:
    """
    Authenticated handle to one Odoo database under one credential profile.

    Construct via the classmethods `as_agent()` / `as_admin()` rather than
    directly, so the credential intent is explicit at every call site.
    """

    def __init__(self, url: str, db: str, username: str, password: str) -> None:
        self._url = url.rstrip("/")
        self._db = db
        self._username = username
        self._password = password
        self._uid: int | None = None
        # allow_none=True: some Odoo methods return structures containing None.
        self._common = xmlrpc.client.ServerProxy(
            f"{self._url}/xmlrpc/2/common", allow_none=True
        )
        self._models = xmlrpc.client.ServerProxy(
            f"{self._url}/xmlrpc/2/object", allow_none=True
        )

    # -- constructors --------------------------------------------------------

    @classmethod
    def as_agent(cls) -> "OdooClient":
        """Client using the scoped, non-superuser agent account."""
        s = get_settings().odoo
        return cls(s.url, s.db, s.agent_username, s.agent_password)

    @classmethod
    def as_admin(cls) -> "OdooClient":
        """Client using the admin account (setup/seed only)."""
        s = get_settings().odoo
        return cls(s.url, s.db, s.username, s.password)

    # -- auth ----------------------------------------------------------------

    @retry(
        reraise=True,
        retry=retry_if_exception_type(_TRANSIENT),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=1, max=8),
    )
    def authenticate(self) -> int:
        """Resolve and cache the uid for this credential profile."""
        if self._uid is not None:
            return self._uid
        uid = self._common.authenticate(
            self._db, self._username, self._password, {}
        )
        if not uid:
            raise OdooError(
                f"Autenticación fallida para el usuario {self._username!r} "
                f"en la base {self._db!r}. Revisa credenciales/permisos."
            )
        self._uid = uid
        logger.info("odoo_auth | user=%s | uid=%s", self._username, uid)
        return uid

    @property
    def uid(self) -> int:
        return self.authenticate()

    # -- generic ORM call ----------------------------------------------------

    @retry(
        reraise=True,
        retry=retry_if_exception_type(_TRANSIENT),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=1, max=8),
    )
    def execute_kw(
        self,
        model: str,
        method: str,
        args: list[Any] | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """
        Call `model.method(*args, **kwargs)` over XML-RPC.

        Mirrors Odoo's external API exactly. Retries only transient transport
        errors; application Faults propagate.
        """
        uid = self.authenticate()
        return self._models.execute_kw(
            self._db,
            uid,
            self._password,
            model,
            method,
            args or [],
            kwargs or {},
        )

    # -- convenience wrappers ------------------------------------------------

    def search_read(
        self,
        model: str,
        domain: list[Any] | None = None,
        fields: list[str] | None = None,
        limit: int | None = None,
        order: str | None = None,
    ) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {"fields": fields or []}
        if limit is not None:
            kwargs["limit"] = limit
        if order is not None:
            kwargs["order"] = order
        return self.execute_kw(model, "search_read", [domain or []], kwargs)

    def read_group(
        self,
        model: str,
        domain: list[Any],
        fields: list[str],
        groupby: list[str],
    ) -> list[dict[str, Any]]:
        return self.execute_kw(
            model,
            "read_group",
            [domain, fields, groupby],
            {"lazy": False},
        )
