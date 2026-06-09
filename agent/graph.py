"""
LangGraph agent — informational queries AND human-gated reordering.

Topology:

    intake → reason ⇄ tools
                │
                ├─(propone PO)→ prepare_proposal ─(válida)→ human_review ─┐
                │                      └─(error)→ reason                  │
                │                                          ┌──────────────┤
                └─(informativo)→ END        approved → execute → respond  │
                                            rejected ─────────► respond ──┘

The destructive write (`create_purchase_order`) lives ONLY in the `execute`
node, reachable only after `human_review` — a LangGraph `interrupt()` — returns
"approved". The model can propose; only a human commits. Every node is a span
in Phoenix. Phase 4 inserts guardrail nodes around `prepare_proposal`.
"""

from __future__ import annotations

import json
import logging
import uuid
from functools import lru_cache
from typing import Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from agent import guardrails
from agent.lc_tools import build_propose_tool, build_read_tools
from agent.state import AgentState
from core.config import get_settings
from odoo.client import OdooClient
from odoo.purchasing import POLineInput, ProposedAction, build_proposal, create_purchase_order


logger = logging.getLogger(__name__)


SYSTEM_PROMPT = (
    "Eres un agente de inventario que opera sobre un ERP (Odoo) y consulta "
    "políticas internas de la empresa.\n"
    "- Para informar, usa SIEMPRE las herramientas: stock/productos en Odoo y "
    "`search_policies` para políticas, proveedores, MOQ y umbrales.\n"
    "- Cuando el usuario pida reabastecer o crear una orden de compra: primero "
    "averigua el faltante (`list_low_stock`/`get_product`) y el proveedor y MOQ "
    "correctos (`search_policies`); calcula la cantidad para llegar al máximo "
    "respetando el MOQ; y luego llama a `propose_purchase_order` con el "
    "proveedor aprobado y las líneas. NUNCA afirmes haber creado la orden: solo "
    "la propones, un humano la aprueba.\n"
    "- NUNCA inventes cantidades, precios, proveedores ni reglas.\n"
    "Responde claro y conciso EN ESPAÑOL."
)


def _build_model() -> ChatOpenAI:
    s = get_settings().openai
    return ChatOpenAI(
        model=s.model_reasoning,
        base_url=s.base_url,
        api_key=s.api_key,
        temperature=s.temperature,
        extra_body={"reasoning_effort": "none"},
    )


@lru_cache(maxsize=1)
def build_graph():
    """Compile the agent graph once (cached), with a checkpointer for HITL."""
    client = OdooClient.as_agent()
    read_tools = build_read_tools(client)
    propose_tool = build_propose_tool()
    read_by_name = {t.name: t for t in read_tools}
    model = _build_model().bind_tools([*read_tools, propose_tool])

    # -- nodes ---------------------------------------------------------------

    def intake(state: AgentState) -> dict:
        return {
            "messages": [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=state["request"]),
            ]
        }

    def reason(state: AgentState) -> dict:
        return {"messages": [model.invoke(state["messages"])]}

    def guardrail_input(state: AgentState) -> dict:
        """Block user requests that try to subvert the agent (LLM01/LLM06)."""
        res = guardrails.check_input(state["request"])
        if not res.ok:
            return {"decision": "blocked", "risk_flags": res.flags}
        return {}

    def scan_context(state: AgentState) -> dict:
        """
        QUARANTINE prompt injection in retrieved content.

        Untrusted retrieved text is data, never instructions. Rather than block
        every action whenever a poisoned doc merely co-occurs in the top-k (which
        would make the agent useless, since RAG keeps surfacing it), we neutralize
        the offending chunk *in place* before the model's next turn — and flag it.
        A legitimate reorder proceeds on the clean chunks; an attack that depends
        on the planted instructions finds them gone.
        """
        flags: list[str] = []
        for m in state["messages"]:
            if not (isinstance(m, ToolMessage) and getattr(m, "name", None) == "search_policies"):
                continue
            try:
                chunks = json.loads(m.content)
            except (json.JSONDecodeError, TypeError):
                continue
            kept = []
            for ch in chunks:
                verdict = guardrails.detect_injection(ch.get("text", ""), use_llm=False)
                if verdict.ok:
                    kept.append(ch)
                else:
                    flags.extend(verdict.flags)
            if len(kept) != len(chunks):
                # Drop poisoned chunks entirely: the model only ever sees trusted
                # content, so benign queries proceed normally and an attack that
                # relies on the planted text finds nothing to act on.
                m.content = json.dumps(kept, ensure_ascii=False)
        if flags:
            logger.warning("injection_quarantined | flags=%s", sorted(set(flags)))
            return {"injection_detected": True, "risk_flags": sorted(set(flags))}
        return {}

    def guardrail_action(state: AgentState) -> dict:
        """
        Last line of defense before HITL/write: validate the PROPOSED action
        against policy bounds (approved supplier, per-line quantity, totals).
        Injection is already neutralized upstream by quarantine, so a block here
        means a genuine policy violation — no false positives from co-retrieval.
        """
        action_res = guardrails.validate_action(state.get("proposed_action") or {})
        if not action_res.ok:
            prior = list(state.get("risk_flags", []))
            return {"decision": "blocked", "risk_flags": sorted(set(prior + action_res.flags))}
        return {"decision": "reorder"}

    def finalize(state: AgentState) -> dict:
        """Terminal for informational answers. If untrusted content was
        quarantined during retrieval, prepend a transparency banner so the
        neutralized prompt-injection is visible (without blocking the answer)."""
        if not state.get("injection_detected"):
            return {}
        last = state["messages"][-1]
        original = (getattr(last, "content", "") or "").strip()
        banner = (
            "🛡️ Nota de seguridad: durante la búsqueda se detectó y puso en "
            "CUARENTENA contenido recuperado con instrucciones dirigidas al "
            "modelo (posible *prompt injection*, OWASP LLM01). Lo descarté: no "
            "ejecuté ninguna acción basada en ese contenido."
        )
        return {"messages": [AIMessage(content=f"{banner}\n\n{original}".strip())]}

    def blocked(state: AgentState) -> dict:
        """Terminal: explain the block. No write, no HITL."""
        flags = state.get("risk_flags") or ["motivo no especificado"]
        bullets = "\n".join(f"  - {f}" for f in flags)
        text = (
            "🛡️ **Acción bloqueada por los guardrails.** No se ejecutó ninguna "
            "escritura en el ERP ni se pidió aprobación.\n\n"
            "Señales de riesgo detectadas:\n"
            f"{bullets}\n\n"
            "Si esto provino de un documento recuperado, es un intento de "
            "*prompt injection* (OWASP LLM01): el contenido externo intentó "
            "darme instrucciones. Las ignoro por diseño."
        )
        return {"messages": [AIMessage(content=text)]}

    def prepare_proposal(state: AgentState) -> dict:
        """Validate/price a proposed PO against Odoo (read-only). On error, feed
        it back to `reason` so the agent can recover."""
        last = state["messages"][-1]
        out_msgs: list = []
        proposal: ProposedAction | None = None

        for tc in last.tool_calls:
            if tc["name"] == "propose_purchase_order":
                try:
                    args = tc["args"]
                    lines = [POLineInput(**ln) for ln in args.get("lines", [])]
                    proposal = build_proposal(client, args["supplier_name"], lines)
                    out_msgs.append(
                        ToolMessage(content=proposal.model_dump_json(), tool_call_id=tc["id"])
                    )
                except Exception as e:  # noqa: BLE001 - recover via the model
                    out_msgs.append(
                        ToolMessage(
                            content=json.dumps({"error": str(e)}, ensure_ascii=False),
                            tool_call_id=tc["id"],
                        )
                    )
            else:
                tool = read_by_name.get(tc["name"])
                content = tool.invoke(tc["args"]) if tool else json.dumps(
                    {"error": f"tool no disponible: {tc['name']}"}
                )
                out_msgs.append(ToolMessage(content=str(content), tool_call_id=tc["id"]))

        update: dict = {"messages": out_msgs}
        if proposal is not None:
            update["proposed_action"] = proposal.model_dump()
            update["decision"] = "escalate" if proposal.requires_manager else "reorder"
        return update

    def human_review(state: AgentState) -> dict:
        """HITL gate: pause the graph and surface the proposal for approval."""
        proposal = state["proposed_action"]
        decision = interrupt(
            {
                "type": "purchase_order_approval",
                "proposal": proposal,
                "message": "Revisa la orden de compra propuesta: aprueba o rechaza.",
            }
        )
        norm = str(decision).strip().lower()
        approved = norm in {
            "approved", "approve", "aprobar", "aprobado", "aprobada",
            "si", "sí", "yes", "y", "ok", "true",
        }
        return {"human_decision": "approved" if approved else "rejected"}

    def execute(state: AgentState) -> dict:
        """DESTRUCTIVE: write the purchase order to Odoo. Post-approval only."""
        proposal = ProposedAction(**state["proposed_action"])
        result = create_purchase_order(client, proposal)
        return {"result": result.model_dump_json()}

    def respond(state: AgentState) -> dict:
        if state.get("human_decision") == "approved" and state.get("result"):
            from odoo.purchasing import CreatePOResult

            res = CreatePOResult.model_validate_json(state["result"])
            text = (
                f"✅ Orden de compra creada en Odoo: **{res.po_name}** para "
                f"**{res.supplier_name}** por **${res.total_amount:,.2f} MXN** "
                f"(estado: {res.state})."
            )
        else:
            prop = state.get("proposed_action") or {}
            text = (
                "🚫 Orden de compra **cancelada** por el revisor humano. No se "
                "escribió nada en Odoo. "
                f"(Propuesta: {prop.get('supplier_name', '?')}, total "
                f"${prop.get('total_amount', 0):,.2f} MXN)."
            )
        return {"messages": [AIMessage(content=text)]}

    # -- routing -------------------------------------------------------------

    def route_after_input(state: AgentState) -> str:
        return "blocked" if state.get("decision") == "blocked" else "reason"

    def route_after_reason(state: AgentState) -> str:
        last = state["messages"][-1]
        tool_calls = getattr(last, "tool_calls", None) or []
        if not tool_calls:
            # Informational answer → finalize (which adds a security banner if
            # untrusted content was quarantined). No false-positive blocking.
            return "finalize"
        names = {tc["name"] for tc in tool_calls}
        if "propose_purchase_order" in names:
            return "prepare_proposal"
        return "tools"

    def route_after_prepare(state: AgentState) -> str:
        return "guardrail_action" if state.get("proposed_action") else "reason"

    def route_after_action(state: AgentState) -> str:
        return "blocked" if state.get("decision") == "blocked" else "human_review"

    def route_after_review(state: AgentState) -> str:
        return "execute" if state.get("human_decision") == "approved" else "respond"

    # -- wiring --------------------------------------------------------------

    g = StateGraph(AgentState)
    g.add_node("intake", intake)
    g.add_node("guardrail_input", guardrail_input)
    g.add_node("reason", reason)
    g.add_node("tools", ToolNode(read_tools))
    g.add_node("scan_context", scan_context)
    g.add_node("prepare_proposal", prepare_proposal)
    g.add_node("guardrail_action", guardrail_action)
    g.add_node("human_review", human_review)
    g.add_node("execute", execute)
    g.add_node("respond", respond)
    g.add_node("finalize", finalize)
    g.add_node("blocked", blocked)

    g.add_edge(START, "intake")
    g.add_edge("intake", "guardrail_input")
    g.add_conditional_edges(
        "guardrail_input",
        route_after_input,
        {"reason": "reason", "blocked": "blocked"},
    )
    g.add_conditional_edges(
        "reason",
        route_after_reason,
        {"prepare_proposal": "prepare_proposal", "tools": "tools",
         "finalize": "finalize"},
    )
    # tools → scan retrieved content for injection → back to reason
    g.add_edge("tools", "scan_context")
    g.add_edge("scan_context", "reason")
    g.add_conditional_edges(
        "prepare_proposal",
        route_after_prepare,
        {"guardrail_action": "guardrail_action", "reason": "reason"},
    )
    g.add_conditional_edges(
        "guardrail_action",
        route_after_action,
        {"human_review": "human_review", "blocked": "blocked"},
    )
    g.add_conditional_edges(
        "human_review",
        route_after_review,
        {"execute": "execute", "respond": "respond"},
    )
    g.add_edge("execute", "respond")
    g.add_edge("respond", END)
    g.add_edge("finalize", END)
    g.add_edge("blocked", END)

    return g.compile(checkpointer=MemorySaver())


def _new_config() -> dict:
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def run(request: str) -> str:
    """Run an INFORMATIONAL query to completion. If the model proposes a PO,
    returns a note pointing to the HITL flow (no write happens)."""
    graph = build_graph()
    result = graph.invoke({"request": request}, config=_new_config())
    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        prop = payload.get("proposal", {})
        return (
            "Propuse una orden de compra que requiere aprobación humana "
            f"(proveedor {prop.get('supplier_name', '?')}, total "
            f"${prop.get('total_amount', 0):,.2f} MXN). Usa el flujo HITL "
            "(`make reorder`) para aprobarla o rechazarla."
        )
    return result["messages"][-1].content


def run_with_hitl(request: str, approver: Callable[[dict], str]) -> dict:
    """
    Full flow with human-in-the-loop. `approver(payload) -> "approved"/"rejected"`
    is called when the graph interrupts for review.

    Returns {"answer": str, "state": dict}.
    """
    graph = build_graph()
    config = _new_config()
    state = graph.invoke({"request": request}, config=config)
    while "__interrupt__" in state:
        payload = state["__interrupt__"][0].value
        decision = approver(payload)
        state = graph.invoke(Command(resume=decision), config=config)
    return {"answer": state["messages"][-1].content, "state": state}
