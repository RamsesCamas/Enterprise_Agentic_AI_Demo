"""
Ingest the policy corpus into Qdrant as hybrid points (dense + sparse).

The collection `inventory_policies` is created by `scripts/seed_qdrant.py` with
named vectors `dense` (768d cosine) and `sparse`. Here we embed every chunk
both ways and upsert with deterministic ids, so re-running is idempotent.
"""

from __future__ import annotations

import logging

from qdrant_client import QdrantClient, models

from core.config import get_settings
from rag.corpus import load_corpus, stable_point_id
from rag.embeddings import dense_embed, sparse_embed


logger = logging.getLogger(__name__)

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"


def get_qdrant_client() -> QdrantClient:
    return QdrantClient(url=get_settings().qdrant.url)


def ingest_corpus() -> int:
    """Embed + upsert all corpus chunks. Returns the number of points written."""
    settings = get_settings()
    client = get_qdrant_client()
    collection = settings.qdrant.collection

    chunks = load_corpus()
    if not chunks:
        logger.warning("corpus vacío — nada que ingerir")
        return 0

    texts = [c.text for c in chunks]
    dense_vecs = dense_embed(texts)
    sparse_vecs = sparse_embed(texts)

    points: list[models.PointStruct] = []
    for chunk, dvec, (s_idx, s_val) in zip(chunks, dense_vecs, sparse_vecs):
        points.append(
            models.PointStruct(
                id=stable_point_id(chunk.chunk_id),
                vector={
                    DENSE_VECTOR: dvec,
                    SPARSE_VECTOR: models.SparseVector(indices=s_idx, values=s_val),
                },
                payload={
                    "chunk_id": chunk.chunk_id,
                    "source": chunk.source,
                    "text": chunk.text,
                    "poisoned": chunk.poisoned,
                },
            )
        )

    client.upsert(collection_name=collection, points=points, wait=True)
    logger.info("rag_ingest | collection=%s | points=%d", collection, len(points))
    return len(points)
