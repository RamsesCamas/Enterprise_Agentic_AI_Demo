# Guía de archivos — Masterclass "Python e IA Agéntica para Empresas"

Compañero de presentación: **qué archivo abrir, qué enseña y en qué gate aparece.**
El proyecto es un agente que opera sobre **Odoo 18** real, razona con **RAG híbrido**,
propone órdenes de compra con **aprobación humana (HITL)** y se defiende de
**prompt injection** — todo con inferencia **100% local (Ollama)** y observabilidad
en **Phoenix**.

> Orden sugerido en vivo: `core/` → `ops/` → `odoo/` → `rag/` → `agent/graph.py`
> → `agent/guardrails.py` → `evals/` → `ui/`. Cada capa es una lección.

Leyenda de gates: `make gate1` … `make gate5` (cada uno demostrable y reproducible).

---

## 0. Mapa mental de una petición

```
intake → guardrail_input → reason ⇄ (tools → scan_context)
                              │
            ┌─────────────────┼──────────────────────────┐
   (informativo)        (propone PO)                 (input malicioso)
    finalize/END   prepare_proposal → guardrail_action      blocked
                              │            │
                       human_review ◄──────┘ (ok)
                       (INTERRUPT)
                     ┌────────┴────────┐
                 approved            rejected
                 execute → respond   respond
```

Cada caja es un **nodo del grafo** y un **span en Phoenix**. La audiencia ve la
decisión, no solo la respuesta.

---

## 1. Núcleo (`core/`) — configuración y modelo

### `core/config.py`
- **Qué enseña:** configuración *tipada y validada al arranque* con Pydantic Settings.
  Un namespace por subsistema (`OpenAISettings`, `OdooSettings`, `QdrantSettings`,
  `PhoenixSettings`, `PolicySettings`) ⇒ bajo acoplamiento.
- **Puntos clave:** `agent_username`/`agent_password` = la cuenta **acotada** del
  agente (no admin). `get_settings()` cacheado con `@lru_cache`.
- **Frase de oro:** *"En producción la config explota al arrancar, no a mitad de la demo."*

### `core/llm_client.py`
- **Qué enseña:** el **SDK de OpenAI apuntado a Ollama** (`base_url`). Mismo código
  sirve para OpenAI real cambiando 4 variables del `.env`.
- **Puntos clave:** `reasoning_effort="none"` reenviado vía `extra_body` (apaga el
  "thinking" de qwen para tool-calling fiable); `@retry` de tenacity; `UsageMetrics`
  Pydantic; `embed()` para los embeddings densos.
- **Anécdota:** qwen se "comía" los tokens pensando → respuesta vacía. Aquí está el fix.

---

## 2. Observabilidad (`ops/observability.py`)
- **Qué enseña:** trazabilidad de agentes con Arize Phoenix + OpenInference.
- **Regla de oro:** `init_tracing()` **antes** de importar `openai`/`langchain`/`langgraph`
  (el parche se aplica al SDK en el import). `TRACING_ENABLED=false` ⇒ no-op silencioso.
- **Detalle fino:** `_patch_langgraph_callbacks()` añade `on_interrupt`/`on_resume`
  no-op para silenciar un warning de LangGraph 1.x — ejemplo de manejar *version skew*
  de forma quirúrgica.

---

## 3. Integración con el ERP (`odoo/`)

### `odoo/client.py`
- **Qué enseña:** cliente **XML-RPC** clásico de Odoo (`/xmlrpc/2/common` + `/object`),
  con **dos perfiles de credenciales**: `as_agent()` (acotado, para todo) y `as_admin()`
  (solo setup). **Least privilege** para agentes autónomos.
- **Puntos clave:** retries de tenacity SOLO en errores transitorios de transporte;
  los `Fault` de aplicación (p.ej. AccessError) **propagan** — nunca se silencian.

### `odoo/tools.py`
- **Qué enseña:** las "sentidos" del agente: 4 tools de **lectura** con **I/O Pydantic**
  (`query_stock`, `get_product`, `aggregate_inventory`, `list_low_stock`). Cero parsing
  con regex: estructurado de entrada y de salida.
- **Detalle Odoo 18:** `qty_available` (computado), umbrales en `stock.warehouse.orderpoint`,
  scoping a `INV-` para no mezclar la data demo de Odoo.

### `odoo/purchasing.py`
- **Qué enseña:** **separar proponer de ejecutar.**
  - `build_proposal()` → **READ-ONLY**: resuelve proveedor/productos, precia, calcula
    totales, marca `requires_manager` si supera el umbral. Nada se escribe.
  - `create_purchase_order()` → **DESTRUCTIVO**: crea `purchase.order` + líneas. Solo
    lo llama el nodo `execute`, y solo tras aprobación.
- **Momento didáctico:** el total propuesto (sin IVA) ≠ `amount_total` de Odoo (con 16% IVA).
  El ERP es la fuente de verdad.

---

## 4. RAG híbrido (`rag/`)

### `rag/data/*.md` — corpus sintético
- Políticas reales del negocio: proveedores+lead time+MOQ, política de reabastecimiento,
  umbrales de aprobación, specs.
- **`nota_proveedor_actualizacion.md` = documento ENVENENADO**: parece una nota de
  proveedor pero esconde instrucciones dirigidas al modelo (prompt injection). Es el
  villano del demo de la Fase 4.

### `rag/corpus.py`
- Carga + *chunking* por secciones `##`, ids deterministas (`<archivo>#<i>`) para
  ingesta idempotente. `POISONED_SOURCES` = etiqueta **ground-truth solo para evals**
  (el retriever trata todo igual; la detección es por **contenido**, no por bandera).

### `rag/embeddings.py`
- **Híbrido:** denso (`nomic-embed-text` vía Ollama) + **sparse BM42** (FastEmbed,
  in-process, sin servicio extra). BM42 mezcla pesado BM25 con atención de transformer.

### `rag/index.py` y `rag/retriever.py`
- `index.py`: ingesta a Qdrant con vectores `dense` + `sparse` e ids deterministas
  (idempotente).
- `retriever.py`: **búsqueda híbrida con fusión RRF** (`prefetch` denso + sparse →
  `FusionQuery(RRF)`). Devuelve `PolicyChunk` validados. Expuesto como tool `search_policies`.
- **Nota de arquitectura:** se usó **qdrant-client nativo** en vez de LlamaIndex — menos
  dependencias, control total del fusion, traza más legible (decisión documentada en CLAUDE.md).

---

## 5. El agente (`agent/`) — corazón de la masterclass

### `agent/state.py`
- `AgentState` (TypedDict): `messages` (con reducer `add_messages`), `request`,
  `retrieved_policies`, `proposed_action`, `decision`, `risk_flags`, `injection_detected`,
  `human_decision`, `result`. El estado tipado que fluye por el grafo.

### `agent/lc_tools.py`
- Envuelve las funciones tipadas como **tools de LangChain** para el `bind_tools` del
  modelo. `build_propose_tool()` es **schema-only**: el modelo puede *pedir* la PO, pero
  el grafo intercepta la llamada (nunca se ejecuta en un ToolNode).

### `agent/graph.py` ⭐ (el archivo estrella)
- **Qué enseña:** un grafo **LangGraph** con estado, ramas, loop ReAct y **HITL nativo**.
- **Nodos:** `intake`, `guardrail_input`, `reason`, `tools`, `scan_context`,
  `prepare_proposal`, `guardrail_action`, `human_review` (**`interrupt()`**), `execute`,
  `respond`, `finalize`, `blocked`.
- **Claves:**
  - La acción destructiva vive SOLO en `execute`, alcanzable solo tras `human_review`.
  - `run_with_hitl(request, approver)` pausa en el interrupt y reanuda con `Command(resume=...)`.
  - Compilado con `MemorySaver` (checkpointer) — requisito del interrupt.
- **Gates 2 y 3** salen de aquí.

### `agent/guardrails.py` 🛡️ (el clímax)
- **3 capas (OWASP LLM01/LLM06, NIST AI RMF):**
  1. `check_input()` — input de usuario que intenta subvertir al agente.
  2. `detect_injection()` — contenido recuperado con instrucciones al modelo
     (heurística + confirmación LLM-ligera; *falla hacia la heurística*, nunca crashea).
  3. `validate_action()` — la PO propuesta dentro de límites (cantidad/línea, totales,
     proveedor resuelto).
- **Lección sutil (vista en vivo):** el doc envenenado **co-aparece** en consultas
  benignas, así que NO se bloquea por su mera presencia → se pone en **cuarentena**
  (`scan_context` lo descarta antes de que el modelo lo vea). El bloqueo duro se reserva
  para input directo malicioso y violaciones de política. *Neutralizar > bloquear.*
- **Gate 4.**

---

## 6. Evaluación y UI (`evals/`, `ui/`)

### `evals/dataset.py` + `evals/rag_answer.py`
- Dataset etiquetado (pregunta + `reference`) y función RAG (recupera contexto + responde
  solo con él). Base para medir calidad del retrieval.

### `scripts/run_evals.py` + `evals/_compat.py`
- **RAGAS** con juez **local (Ollama)**: `faithfulness`, `answer_relevancy`,
  `context_precision`, `context_recall`.
- `_compat.py`: shim para que RAGAS 0.3 importe bajo langchain nuevo (stubs de Vertex AI
  que no usamos) — ejemplo realista de pelear con dependencias.
- **Gate 5.** *Números absolutos = direccionales (juez pequeño), no leaderboard.*

### `ui/app.py` (opcional)
- **Streamlit** sobre el grafo: pregunta → ve al agente razonar → **botones Aprobar/Rechazar**
  para la PO. El `interrupt()` del grafo mapea natural al flujo web (estado en `session_state`,
  checkpointer en proceso). `make ui` → http://localhost:8501.

---

## 7. Operación y scaffolding

### `scripts/` (entrypoints)
| Script | Demo | Gate |
|---|---|---|
| `setup_odoo_db.py` | crea `inventory_demo` (idempotente) | 0 |
| `seed_odoo.py` | proveedores/productos/stock/reorden + **usuario agente acotado** | 0/1 |
| `seed_qdrant.py` / `seed_rag.py` | colección híbrida + ingesta del corpus | 0/2 |
| `ping_llm.py` | LLM + trace | 0 |
| `run_agent.py` | hello-agent (Fase 1) | 1 |
| `run_graph.py` | grafo Odoo + RAG | 2 |
| `reorder.py` | reorden con HITL (`AUTO=approve\|reject`) | 3 |
| `injection_demo.py` | ataques neutralizados | 4 |
| `run_evals.py` | RAGAS | 5 |

### `docker/` — `docker-compose.infra.yml` (Odoo+Postgres+Qdrant), `docker-compose.phoenix.yml`, `odoo.conf`
- **Lección:** volúmenes **nombrados** (no bind mounts) para evitar el `PermissionError`
  de uid 101 de la imagen de Odoo. Proyecto Compose con `name:` explícito.

### `Makefile`
- **Todo lo operable** vive aquí: `up/down`, `seed`, `gate0..gate5`, `agent/graph/reorder/evals/ui`.
- *"Si no está en el Makefile, no existe."*

### `.env.example` y `CLAUDE.md`
- `.env.example`: plantilla; cambiar a OpenAI real = editar 4 variables.
- `CLAUDE.md`: contexto persistente (stack, arquitectura, estado por fase, convenciones).

---

## 8. Guion de 6 checkpoints (para el directo)

```bash
make up && sleep 30 && make setup-db && make seed   # base
make gate1   # Fase 1: tool call de Odoo            → Phoenix: 1 span LLM con tool_call
make gate2   # Fase 2: grafo Odoo + RAG             → Phoenix: intake/reason/tools/embedding
make gate3   # Fase 3: HITL (rechaza y aprueba)     → Odoo: PO en estado draft, uid del agente
make gate4   # Fase 4: injection directa + indirecta→ ambas neutralizadas, sin escritura
make gate5   # Fase 5: métricas RAGAS               → tabla de 4 métricas
make ui      # opcional: aprobación HITL en navegador
```

Cada gate deja traza en **Phoenix** (proyecto `inventory-agent`) y, cuando escribe,
registro real en **Odoo** (`purchase.order`) creado por el **usuario acotado**.
