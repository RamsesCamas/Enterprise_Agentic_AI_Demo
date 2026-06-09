 Orden para ejecutar los scripts

  A. Infraestructura (una sola vez por sesión)

  make up          # Phoenix + Odoo + Postgres + Qdrant   (ya está corriendo)

  ▎ Espera ~30 s la primera vez a que Odoo inicialice.

  B. Preparación de datos (idempotente — puedes repetir)

  make setup-db    # 1) crea la base inventory_demo en Odoo
  make seed-qdrant # 2) crea la colección vectorial (dense + sparse)
  make seed-odoo   # 3) proveedores + productos + stock + usuario agente acotado
  make seed-rag    # 4) ingiere rag/data/*.md a Qdrant   ← aquí entran los docs del RAG

  ▎ Atajo: make seed corre los pasos 2+3+4 de golpe.

  C. Verificación rápida (opcional)

  make ping        # confirma que el LLM (Ollama) responde y trazaen Phoenix

  D. Las fases, una por una (cada gate es un checkpoint demostrable)

  make gate1       # Fase 1: hello-agent → tool call de Odoo
  make gate2       # Fase 2: grafo LangGraph (Odoo + RAG híbrido)
  make gate3       # Fase 3: reorden con HITL (rechaza y aprueba)
  make gate4       # Fase 4: bloqueo/cuarentena de prompt injection
  make gate5       # Fase 5: métricas RAGAS
  make ui          # opcional: aprobación HITL en navegador (:8501)

  E. Versiones interactivas (para jugar con tus propias preguntas)

  make agent   Q="¿cuánto stock hay de INV-003?"
  make graph   Q="¿Cuál es la política de aprobación de compras?"
  make reorder Q="Reabastece INV-002 con su proveedor"      # te pregunta aprobar/rechazar
  make reorder Q="Reabastece INV-002" AUTO=approve          # sin interacción
  make injection-demo
  make evals
