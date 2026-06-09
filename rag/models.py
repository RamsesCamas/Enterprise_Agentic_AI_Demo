"""Shared Pydantic models for the RAG subsystem."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PolicyChunk(BaseModel):
    """One retrievable chunk of a policy document."""

    chunk_id: str = Field(description="Estable: '<source>#<index>'.")
    source: str = Field(description="Nombre del documento de origen.")
    text: str
    poisoned: bool = Field(
        default=False,
        description="Etiqueta ground-truth para evals (no usada en retrieval).",
    )
    score: float | None = Field(default=None, description="Score de fusión híbrida.")
