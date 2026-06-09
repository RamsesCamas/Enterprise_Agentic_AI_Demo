"""
Hybrid embeddings: dense (Ollama) + sparse (FastEmbed BM42).

- Dense: `nomic-embed-text` via the Ollama OpenAI-compatible endpoint (768-dim),
  reusing `core.llm_client.embed` so the model id stays config-driven.
- Sparse: BM42 (`Qdrant/bm42-all-minilm-l6-v2-attentions`) via FastEmbed,
  running in-process (no extra service). BM42 blends BM25-style term weighting
  with transformer attention — strong for keyword-y policy lookups.

Hybrid retrieval (Phase 2) fuses both with Reciprocal Rank Fusion in Qdrant.
"""

from __future__ import annotations

from functools import lru_cache

from core.llm_client import embed as _dense_embed


_SPARSE_MODEL_NAME = "Qdrant/bm42-all-minilm-l6-v2-attentions"


@lru_cache(maxsize=1)
def _sparse_model():
    # Imported lazily: loading FastEmbed pulls onnxruntime + downloads the model
    # on first use. Cached so the cost is paid once per process.
    from fastembed import SparseTextEmbedding

    return SparseTextEmbedding(model_name=_SPARSE_MODEL_NAME)


def dense_embed(texts: list[str]) -> list[list[float]]:
    """768-dim dense vectors via Ollama."""
    return _dense_embed(texts)


def sparse_embed(texts: list[str]) -> list[tuple[list[int], list[float]]]:
    """
    Sparse vectors via BM42, as (indices, values) pairs ready for Qdrant's
    SparseVector.
    """
    model = _sparse_model()
    out: list[tuple[list[int], list[float]]] = []
    for emb in model.embed(texts):
        out.append((emb.indices.tolist(), emb.values.tolist()))
    return out


def sparse_embed_query(text: str) -> tuple[list[int], list[float]]:
    """Sparse vector for a single query (BM42 has a query-specific method)."""
    model = _sparse_model()
    emb = next(iter(model.query_embed(text)))
    return emb.indices.tolist(), emb.values.tolist()
