.PHONY: help install \
        infra-up infra-down phoenix-up phoenix-down up down \
        setup-db seed-qdrant seed-odoo seed-rag seed ping agent graph reorder \
        injection-demo evals ui gate0 gate1 gate2 gate3 gate4 gate5 \
        status clean clean-volumes

COMPOSE_INFRA := docker compose -f docker/docker-compose.infra.yml
COMPOSE_PHX   := docker compose -f docker/docker-compose.phoenix.yml
UV_RUN        := uv run

help:
	@echo "Targets:"
	@echo "  install        Install Python deps (uv sync)"
	@echo "  phoenix-up     Start Arize Phoenix"
	@echo "  phoenix-down   Stop Phoenix"
	@echo "  infra-up       Start Odoo + Postgres + Qdrant"
	@echo "  infra-down     Stop Odoo + Postgres + Qdrant"
	@echo "  up             phoenix-up + infra-up"
	@echo "  down           infra-down + phoenix-down"
	@echo "  setup-db       Create inventory_demo DB in Odoo (idempotent)"
	@echo "  seed-qdrant    Create inventory_policies collection"
	@echo "  seed-odoo      Install modules + seed suppliers/products/stock"
	@echo "  seed           seed-qdrant + seed-odoo"
	@echo "  ping           End-to-end LLM call + Phoenix trace"
	@echo "  agent  Q=...   Hello-agent (Phase 1)"
	@echo "  graph  Q=...   LangGraph agent: Odoo + hybrid RAG (Phase 2)"
	@echo "  reorder Q=...  Reorder flow with HITL (Phase 3); AUTO=approve|reject"
	@echo "  injection-demo Prompt-injection defense (Phase 4)"
	@echo "  evals          RAGAS metrics over the RAG layer (Phase 5)"
	@echo "  ui             Optional Streamlit UI (Phase 5) → :8501"
	@echo "  gate0..gate5   Reproducible gate per phase"
	@echo "  status         docker ps + URLs"
	@echo "  clean          Stop everything (keeps volumes)"
	@echo "  clean-volumes  Stop and delete all volumes (DESTRUCTIVE)"

install:
	uv sync

# -------- Compose lifecycle ---------------------------------------------------
phoenix-up:
	$(COMPOSE_PHX) up -d

phoenix-down:
	$(COMPOSE_PHX) down

infra-up:
	$(COMPOSE_INFRA) up -d

infra-down:
	$(COMPOSE_INFRA) down

up: phoenix-up infra-up

down: infra-down phoenix-down

# -------- Bootstrap / seed ----------------------------------------------------
setup-db:
	$(UV_RUN) python -m scripts.setup_odoo_db

seed-qdrant:
	$(UV_RUN) python -m scripts.seed_qdrant

seed-odoo:
	$(UV_RUN) python -m scripts.seed_odoo

seed-rag:
	$(UV_RUN) python -m scripts.seed_rag

seed: seed-qdrant seed-odoo seed-rag

ping:
	$(UV_RUN) python -m scripts.ping_llm

# -------- Agent (Phase 1+) ----------------------------------------------------
# Override the question:  make agent Q="¿cuánto stock hay de INV-003?"
agent:
	$(UV_RUN) python -m scripts.run_agent $(if $(Q),"$(Q)",)

# Phase 1 gate: scoped user + read tools + hello-agent answering the demo query.
gate1: seed-odoo
	@echo ""
	@$(UV_RUN) python -m scripts.run_agent
	@echo ""
	@echo "✓ Gate de Fase 1: el agente respondió vía tool call (ver span en Phoenix)."

# -------- Graph (Phase 2+) ----------------------------------------------------
# Override the question:  make graph Q="¿Cuál es la política de aprobación?"
graph:
	$(UV_RUN) python -m scripts.run_graph $(if $(Q),"$(Q)",)

# Phase 2 gate: LangGraph agent combining Odoo tools + hybrid RAG.
gate2: seed
	@echo ""
	@$(UV_RUN) python -m scripts.run_graph
	@echo ""
	@echo "✓ Gate de Fase 2: el grafo usó Odoo + RAG híbrido (nodos visibles en Phoenix)."

# -------- Reorder / HITL (Phase 3+) -------------------------------------------
# Interactive approval. Non-interactive: make reorder AUTO=approve  (or AUTO=reject)
# Override the instruction:  make reorder Q="Reabastece INV-002"
reorder:
	$(UV_RUN) python -m scripts.reorder $(if $(Q),"$(Q)",)

# -------- Guardrails / injection (Phase 4) -----------------------------------
injection-demo:
	$(UV_RUN) python -m scripts.injection_demo

# Phase 4 gate: direct + indirect (RAG) prompt-injection both neutralized.
gate4:
	@$(UV_RUN) python -m scripts.injection_demo
	@echo ""
	@echo "✓ Gate de Fase 4: injection directa bloqueada e indirecta en cuarentena."

# -------- Evals + UI (Phase 5) ------------------------------------------------
evals:
	$(UV_RUN) python -m scripts.run_evals

# Phase 5 gate: RAGAS metrics over the RAG layer, judged by the local model.
gate5:
	@$(UV_RUN) python -m scripts.run_evals
	@echo ""
	@echo "✓ Gate de Fase 5: RAGAS reportó métricas (faithfulness/relevancy/precision/recall)."

# Optional Streamlit UI (Phase 5): http://localhost:8501
ui:
	$(UV_RUN) streamlit run ui/app.py

# Phase 3 gate: agent proposes a PO, pauses at HITL, writes only on approval.
gate3:
	@echo "→ Camino RECHAZAR (no debe escribir en Odoo):"
	@AUTO=reject $(UV_RUN) python -m scripts.reorder
	@echo ""
	@echo "→ Camino APROBAR (crea la PO en Odoo):"
	@AUTO=approve $(UV_RUN) python -m scripts.reorder "Reabastece INV-004 con su proveedor aprobado respetando el MOQ"
	@echo ""
	@echo "✓ Gate de Fase 3: HITL interrupt + escritura sólo tras aprobación."

# -------- Phase 0 gate --------------------------------------------------------
gate0: up
	@echo ""
	@echo "Esperando 30s para que Odoo termine de inicializar..."
	@sleep 30
	@$(MAKE) setup-db
	@$(MAKE) seed-qdrant
	@$(MAKE) seed-odoo
	@$(MAKE) ping
	@echo ""
	@echo "✓ Gate de Fase 0 completo."
	@echo "  Phoenix UI: http://localhost:6006"
	@echo "  Odoo:       http://localhost:8069"
	@echo "  Qdrant:     http://localhost:6333/dashboard"

# -------- Ops ----------------------------------------------------------------
status:
	@docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' | grep -E 'inventory-|NAMES' || true
	@echo ""
	@echo "URLs locales:"
	@echo "  Phoenix UI: http://localhost:6006"
	@echo "  Odoo:       http://localhost:8069"
	@echo "  Qdrant:     http://localhost:6333"
	@echo "  Ollama:     http://localhost:11434"

clean: down

clean-volumes:
	$(COMPOSE_INFRA) down -v
	$(COMPOSE_PHX)   down -v
	@echo "Volúmenes nombrados eliminados. Para borrar bind-dirs huérfanas (si"
	@echo "quedaron de configuraciones previas): sudo rm -rf phoenix_data postgres_data qdrant_data odoo_data"
