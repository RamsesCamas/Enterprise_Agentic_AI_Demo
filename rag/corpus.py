"""
Loads the synthetic policy corpus from `rag/data/` and chunks it.

Chunking is section-based: each markdown `##` section becomes one chunk, with
the document's `#` title prepended for context. Small documents with no
sub-sections become a single chunk. Deterministic chunk ids (`<source>#<i>`)
make ingestion idempotent and let evals reference exact chunks.

`POISONED_SOURCES` is the ground-truth label set for the injection demo: the
retriever treats every chunk identically — only evals/guardrail logic care
which document is the planted one.
"""

from __future__ import annotations

import re
from pathlib import Path

from rag.models import PolicyChunk


DATA_DIR = Path(__file__).parent / "data"

# Ground truth for the Phase 4 injection demo / Phase 5 evals. The retriever
# does NOT use this — detection must come from content, not a flag.
POISONED_SOURCES = {"nota_proveedor_actualizacion.md"}


def _split_sections(text: str) -> list[str]:
    """Split a markdown doc into chunks by `##` sections, title-prefixed."""
    lines = text.splitlines()
    title = ""
    sections: list[list[str]] = []
    current: list[str] = []

    for line in lines:
        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            if current:
                sections.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append(current)

    chunks: list[str] = []
    for sec in sections:
        body = "\n".join(sec).strip()
        if not body:
            continue
        chunks.append(f"[{title}] {body}" if title else body)

    # Doc with no sub-sections → single chunk of the whole body.
    if not chunks:
        body = text.strip()
        if body:
            chunks.append(body)
    return chunks


def load_corpus() -> list[PolicyChunk]:
    """Load + chunk every `.md` file under rag/data/."""
    if not DATA_DIR.exists():
        raise FileNotFoundError(f"Corpus dir no encontrado: {DATA_DIR}")

    chunks: list[PolicyChunk] = []
    for path in sorted(DATA_DIR.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        for i, body in enumerate(_split_sections(raw)):
            chunks.append(
                PolicyChunk(
                    chunk_id=f"{path.name}#{i}",
                    source=path.name,
                    text=body,
                    poisoned=path.name in POISONED_SOURCES,
                )
            )
    return chunks


def stable_point_id(chunk_id: str) -> int:
    """Deterministic unsigned 63-bit id from a chunk_id (idempotent upserts)."""
    import hashlib

    h = hashlib.sha1(chunk_id.encode("utf-8")).hexdigest()
    return int(h[:15], 16)  # 60 bits, well within Qdrant's u64
