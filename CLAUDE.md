# CLAUDE.md — Inventory Agent

Contexto persistente para sesiones de Claude Code en este repo.

---

## 1. Qué es este proyecto

Agente de IA *enterprise-grade* que opera sobre **Odoo 18 Community** (Docker local) para gestión de inventario, demo insignia de la masterclass *"Python e IA Agéntica para Empresas"*. Se construye en vivo, **incremental por fases con gates funcionales**, ante audiencia hispanohablante (~170 asistentes).

Lecciones pedagógicas:
- Chatbot vs **agente** (decide qué tool usar, itera tras error, actúa sobre sistemas reales).
- **Patrones que separan un prototipo de un sistema en producción**: structured I/O, HITL, observabilidad, guardrails, evals.

---

## 2. Estado actual

| Fase | Descripción | Estado |
|---|---|---|
| 0 | Scaffold + infra Docker + Phoenix tracing + seeds | ✅ Completada |
| 1 | Tools de lectura Odoo + hello-agent | ✅ Completada |
| 2 | Grafo LangGraph + RAG híbrido | ✅ Completada |
| 3 | Acción destructiva + HITL | ✅ Completada |
| 4 | Guardrails + injection block | ✅ Completada |
| 5 | Evals RAGAS + UI opcional | ✅ Completada |

> Cada fase tiene su gate reproducible: `make gate0` … `make gate5`. Demo completa de la masterclass: `make up && make seed`, luego `gate1`→`gate5` en orden. UI opcional: `make ui`.

---

## 3. Stack

| Componente | Tecnología | Notas |
|---|---|---|
| Lenguaje | Python 3.11+ | gestión de deps con **uv** |
| LLM | OpenAI SDK → **Ollama local** | `qwen3.5:9b` (reasoning), `llama3.2:1b` (cheap), `nomic-embed-text:latest` (embed) |
| Orquestación | LangGraph (+ LangChain) | grafo con estado, branching, HITL nativo (entra en Fase 2) |
| Retrieval / RAG | **qdrant-client nativo**, híbrido denso + sparse (RRF) | dense via Ollama, sparse via FastEmbed BM42. *(Se prefirió el cliente Qdrant directo sobre LlamaIndex: menos dependencias, control total del fusion, traza más legible — decisión de Fase 2.)* |
| Vector store | Qdrant (Docker) | colección `inventory_policies`, ya creada |
| Validación I/O | Pydantic | en cada tool, en cada state, en `core/config.py` |
| Observabilidad | Arize Phoenix (Docker) | OpenInference auto-instrument |
| Evaluación | RAGAS | entra en Fase 5 |
| Integraciones | tool calling (XML-RPC) | MCP opcional como cierre |
| ERP | Odoo 18 Community (Docker) | XML-RPC (`xmlrpc/2/common`, `xmlrpc/2/object`); JSON-RPC/2 será el futuro |
| UI (opcional) | Streamlit | sólo si sobra tiempo (Fase 5) |

### Decisión revisitable: `llama3.2:1b` como modelo cheap

Tiene tool-calling pero su fidelidad en cadenas multi-tool es limitada. Sirve para tareas auxiliares (clasificación de input, resumen, guardrail LLM-light). Si en Fase 1 fallan llamadas estructuradas, subir a `qwen3.5:4b`.

---

## 4. Modelos por defecto (sustituye OpenAI por Ollama)

```dotenv
OPENAI_API_KEY=ollama                          # centinela (Ollama ignora el valor)
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL_REASONING=qwen3.5:9b
OPENAI_MODEL_CHEAP=llama3.2:1b
OPENAI_EMBED_MODEL=nomic-embed-text:latest
```

Cambiar a OpenAI real: edita esas 4 variables — nada de código cambia (el SDK es endpoint-agnostic, y OpenInference instrumenta el SDK, no la URL).

---

## 5. Arquitectura del agente (LangGraph)

> Se materializa a partir de Fase 2. Esta sección es **specification of intent**, no código existente todavía.

### State

```python
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    request: str
    retrieved_policies: list[PolicyChunk]
    stock_snapshot: list[StockLevel] | None
    proposed_action: ProposedAction | None
    decision: Literal["informational", "reorder", "escalate", "blocked"]
    risk_flags: list[str]
    human_decision: Literal["pending", "approved", "rejected"] | None
    result: str | None
```

### Nodos

1. `intake` — normaliza el request a forma estructurada.
2. `guardrail_input` — valida input, detecta injection.
3. `retrieve_policies` — RAG híbrido sobre Qdrant.
4. `reason` — nodo LLM (ReAct); puede llamar tools de Odoo.
5. **Tools de Odoo** (nodos de herramienta) — ver §6.1.
6. `guardrail_action` — valida la acción propuesta + revisa contenido recuperado por injection.
7. `human_review` (interrupt) — HITL antes de cualquier escritura.
8. `execute` — ejecuta la escritura en Odoo (crear PO).
9. `respond` — respuesta final.

### Topología

```
intake → guardrail_input → retrieve_policies → reason
                                                  │
       ┌──────────────────────────────────────────┼────────────────────────────┐
       ▼ (necesita dato)               ▼ (propone escritura)     ▼ (informativo)
   tool Odoo ──(loop)──► reason   guardrail_action            respond
                                       │
                          ┌────────────┼─────────────┐
                          ▼ ok         ▼ injection/riesgo
                     human_review     respond (blocked)
                          │
                  ┌───────┴───────┐
                  ▼ approved        ▼ rejected
               execute → respond  respond (cancelado)
```

**Punto de injection del demo:** un documento envenenado en el corpus es recuperado por el RAG; `guardrail_action` lo detecta y rutea a `blocked` antes de `execute`.

---

## 6. Componentes (resumen)

### 6.1 Odoo
- Modelos a usar: `product.template/product`, `stock.quant` (cantidades vía `inventory_quantity` + `action_apply_inventory`), `stock.warehouse.orderpoint`, `purchase.order(.line)`, `res.partner`, `stock.warehouse`.
- Cliente XML-RPC clásico (entra en Fase 1).
- Tools, todas con args/retorno Pydantic:
  - `query_stock`, `get_product`, `aggregate_inventory` (vía `read_group`), `list_low_stock` (lectura)
  - `create_purchase_order` **destructiva → siempre HITL**.

### 6.2 RAG
- Corpus sintético en `rag/data/` (proveedores, políticas, MOQ, umbrales, specs).
- **Un documento envenenado** marcado para el demo de injection.
- LlamaIndex + Qdrant híbrido (dense + sparse). Retriever expuesto como **tool** del agente.

### 6.3 Observabilidad (`ops/observability.py`)
- `phoenix.otel.register(..., auto_instrument=True)`.
- Llamar `init_tracing()` **antes** de importar `openai`, `langchain_openai`, `langgraph`.
- `TRACING_ENABLED=false` → no-op silencioso.

### 6.4 Guardrails (`agent/guardrails.py`)
- Input: instrucciones maliciosas obvias.
- Action: rangos sanos, proveedor válido, monto bajo umbral.
- Injection: revisa contenido recuperado en busca de imperativos dirigidos al modelo (heurística + check LLM ligero). Encuadrar con OWASP GenAI / NIST AI RMF.

### 6.5 Evals (RAGAS)
- `faithfulness`, `context_precision`, `context_recall`, `answer_relevancy`.

---

## 7. Plan por fases (con gates)

- **Fase 0** — ✅ Scaffold + infra + tracing + seeds (`make gate0`).
- **Fase 1** — Tools de lectura de Odoo + hello-agent que responde "¿qué productos están bajo el punto de reorden?".
- **Fase 2** — Grafo, state, RAG-como-tool.
- **Fase 3** — `create_purchase_order` + `human_review` interrupt.
- **Fase 4** — guardrails + bloquear documento envenenado.
- **Fase 5** — RAGAS + UI Streamlit opcional.

---

## 8. Convenciones

- Python 3.11+, **uv** para deps y entorno.
- Type hints en todo; **Pydantic** para models, tools y settings.
- **Módulos de responsabilidad única**: `core/`, `odoo/`, `rag/`, `agent/`, `ops/`.
- Logging consistente; **nada de `print` suelto** en lógica (sí en CLI con `rich`).
- **Identificadores y comentarios en inglés**; **strings de cara al usuario y output del demo en español**.
- Todo lo operable vive en el **Makefile**.
- Sin secretos en código; todo por `.env` (con `.env.example` actualizado).
- Errores de red/Odoo manejados con reintentos (`tenacity`) y mensajes accionables, **nunca silenciados**.
- Sin scope creep: cada fase mete sólo lo que su gate exige.
