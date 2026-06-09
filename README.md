# Inventory Agent — Masterclass de Agentes IA Empresariales

Agente de inventario *enterprise-grade* en Python, construido en vivo durante la masterclass **"Python e IA Agéntica para Empresas"** (3 h, YouTube). Opera sobre **Odoo 18 Community** real (en Docker), razona sobre stock + políticas, propone órdenes de compra y las ejecuta sólo tras **aprobación humana (HITL)**.

El proyecto se construye de forma **incremental por fases**, cada una con un *gate* funcional reproducible.

```
Fase 0  ✅  Scaffold + infra Docker + Phoenix tracing + seeds        → make gate0
Fase 1  ✅  Tools de lectura de Odoo (XML-RPC) + hello-agent          → make gate1
Fase 2  ✅  Grafo LangGraph + RAG híbrido (Qdrant, dense+sparse RRF)  → make gate2
Fase 3  ✅  Acción destructiva (PO) + Human-in-the-Loop               → make gate3
Fase 4  ✅  Guardrails + bloqueo de prompt injection                  → make gate4
Fase 5  ✅  Evaluación RAGAS + (opcional) UI Streamlit                → make gate5
```

> **Estado**: las 6 fases completas y verificadas (ver `CLAUDE.md`).

---

## Quick start

Pre-requisitos:

- **Docker** + **Docker Compose v2** (verifica con `docker compose version`).
- **uv** (`curl -LsSf https://astral.sh/uv/install.sh | sh`).
- **Ollama** corriendo en `localhost:11434` con los modelos:
  - `qwen3.5:9b` (reasoning)
  - `llama3.2:1b` (cheap)
  - `nomic-embed-text:latest` (embeddings)

  Descarga modelos faltantes con `ollama pull qwen3.5:9b` etc.

```bash
# 1) Setup
cp .env.example .env
uv sync

# 2) Levantar infraestructura (Phoenix + Odoo + Postgres + Qdrant)
make up

# 3) Esperar ~30s a que Odoo inicialice por primera vez, luego:
make setup-db        # crea la DB inventory_demo con demo data
make seed            # Odoo (proveedores/productos/stock + usuario agente acotado),
                     # colección Qdrant y corpus de políticas (RAG)

# 4) Recorrer los gates en orden (cada uno es un checkpoint demostrable):
make gate1           # hello-agent responde vía tool call de Odoo
make gate2           # grafo LangGraph combinando Odoo + RAG híbrido
make gate3           # propone PO y la escribe sólo tras aprobación (HITL)
make gate4           # bloquea/neutraliza prompt injection (directa + vía RAG)
make gate5           # métricas RAGAS sobre la capa RAG

# UI opcional (HITL en navegador):
make ui              # http://localhost:8501
```

Cada gate imprime su resultado y deja trazas en Phoenix (`inventory-agent`): el grafo aparece nodo por nodo (intake → reason → tools → human_review → execute).

---

## URLs locales

| Servicio   | URL                              |
|------------|----------------------------------|
| Phoenix UI | http://localhost:6006            |
| Odoo       | http://localhost:8069            |
| Qdrant     | http://localhost:6333/dashboard  |
| Ollama     | http://localhost:11434           |
| Streamlit  | http://localhost:8501 (`make ui`)|

---

## Estructura

```
.
├─ core/           Config (Pydantic Settings) + LLM client (OpenAI SDK ↔ Ollama)
├─ odoo/           Cliente XML-RPC + tools de lectura + lógica de compras (PO)
├─ rag/            Corpus de políticas + embeddings híbridos + retriever (Qdrant)
├─ agent/          Grafo LangGraph (state, nodos, tools LC) + guardrails
├─ ops/            Observabilidad (Phoenix + OpenInference auto-instrument)
├─ evals/          Dataset etiquetado + harness RAGAS
├─ ui/             UI Streamlit opcional (HITL en navegador)
├─ scripts/        Setup DB + seeds + entrypoints (agent/graph/reorder/evals)
├─ docker/         Compose files para infra + Phoenix + odoo.conf
├─ Makefile        Todo lo operable
├─ .env.example    Plantilla de configuración
└─ CLAUDE.md       Stack / arquitectura / convenciones — contexto persistente
```

---

## Comandos

```bash
make help            # lista todos los targets
make install         # uv sync
make up / down       # arranca / detiene todo
make status          # contenedores corriendo + URLs
make setup-db        # crea inventory_demo en Odoo (idempotente)
make seed            # Odoo + colección Qdrant + corpus RAG (idempotente)
make ping            # llamada LLM + trace
make agent  Q="…"    # hello-agent (Fase 1) con pregunta opcional
make graph  Q="…"    # grafo LangGraph (Fase 2)
make reorder Q="…"   # flujo de reorden con HITL (Fase 3); AUTO=approve|reject
make injection-demo  # ataques de prompt injection neutralizados (Fase 4)
make evals           # métricas RAGAS (Fase 5)
make ui              # UI Streamlit (Fase 5 opcional)
make gate0 … gate5   # gate reproducible de cada fase
make clean-volumes   # DESTRUCTIVO: borra todos los datos persistentes
```

---

## Notas de operación

- **Primera llamada al LLM** puede tardar 20-40 s mientras Ollama carga `qwen3.5:9b` en memoria.
- **Primer arranque de Odoo** tarda ~30 s (migración inicial + creación de tablas).
- `init_tracing()` debe correrse **antes** de importar `openai`, `langchain_openai`, o `langgraph` — OpenInference parchea el SDK al importarse.
- Para apuntar a OpenAI real en lugar de Ollama: edita `OPENAI_API_KEY`, `OPENAI_BASE_URL` (déjalo vacío o `https://api.openai.com/v1`) y los tres model names. Nada más cambia.

---

## Disclaimer

Este proyecto es un **demo didáctico**. Datos sintéticos, Odoo en Docker local con credenciales por defecto. No conectar a una instancia productiva.
