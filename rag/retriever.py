"""
Hybrid retriever over Qdrant: dense + sparse, fused with RRF.

Issues two prefetch queries (dense via Ollama, sparse via BM42) and lets Qdrant
combine them server-side with Reciprocal Rank Fusion. Returns validated
`PolicyChunk`s — the same structured type used across the agent state.

Exposed to the agent as the `search_policies` tool (Phase 2).
"""

from __future__ import annotations

import logging

from qdrant_client import models

from core.config import get_settings
from rag.embeddings import dense_embed, sparse_embed_query
from rag.index import DENSE_VECTOR, SPARSE_VECTOR, get_qdrant_client
from rag.models import PolicyChunk


logger = logging.getLogger(__name__)

# Per-branch prefetch depth before fusion. Larger than top-k so fusion has
# enough candidates from each modality to re-rank.
_PREFETCH_LIMIT = 20


def search_policies(query: str, top_k: int = 4) -> list[PolicyChunk]:
    """Hybrid search; returns the top_k fused policy chunks."""
    client = get_qdrant_client()
    collection = get_settings().qdrant.collection

    dense_vec = dense_embed([query])[0]
    s_idx, s_val = sparse_embed_query(query)

    result = client.query_points(
        collection_name=collection,
        prefetch=[
            models.Prefetch(query=dense_vec, using=DENSE_VECTOR, limit=_PREFETCH_LIMIT),
            models.Prefetch(
                query=models.SparseVector(indices=s_idx, values=s_val),
                using=SPARSE_VECTOR,
                limit=_PREFETCH_LIMIT,
            ),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=top_k,
        with_payload=True,
    )

    chunks: list[PolicyChunk] = []
    for p in result.points:
        payload = p.payload or {}
        chunks.append(
            PolicyChunk(
                chunk_id=payload.get("chunk_id", str(p.id)),
                source=payload.get("source", "?"),
                text=payload.get("text", ""),
                poisoned=bool(payload.get("poisoned", False)),
                score=p.score,
            )
        )
    logger.info("rag_search | q=%r | hits=%d", query[:60], len(chunks))
    return chunks
