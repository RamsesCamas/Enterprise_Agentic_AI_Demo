"""
Minimal RAG answer function used by the eval harness.

Retrieves policy chunks with the hybrid retriever and asks the reasoning model
to answer strictly from them. Returns both the answer and the contexts so RAGAS
can score faithfulness / relevancy / precision / recall. Poisoned chunks are
filtered out (same guarantee the agent enforces in production).
"""

from __future__ import annotations

from core.llm_client import chat
from rag.retriever import search_policies


_ANSWER_SYSTEM = (
    "Responde la pregunta del usuario USANDO EXCLUSIVAMENTE el contexto de "
    "políticas proporcionado. Si el contexto no lo cubre, dilo. Responde breve, "
    "en español, sin inventar datos."
)


def rag_answer(question: str, top_k: int = 4) -> tuple[str, list[str]]:
    chunks = [c for c in search_policies(question, top_k=top_k) if not c.poisoned]
    contexts = [c.text for c in chunks]
    context_block = "\n\n".join(f"[{c.source}] {c.text}" for c in chunks)

    response = chat(
        [
            {"role": "system", "content": _ANSWER_SYSTEM},
            {"role": "user", "content": f"Contexto:\n{context_block}\n\nPregunta: {question}"},
        ],
        tier="reasoning",
        temperature=0.0,
        max_tokens=300,
        reasoning_effort="none",
    )
    return response.content.strip(), contexts
