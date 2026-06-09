"""
Tiny labeled eval set grounded in the synthetic policy corpus.

Each item has a question and a `reference` (ground-truth answer) used by RAGAS
for context_recall / context_precision. Keep answers short and verifiable
against `rag/data/`.
"""

from __future__ import annotations

from pydantic import BaseModel


class EvalItem(BaseModel):
    question: str
    reference: str


EVAL_SET: list[EvalItem] = [
    EvalItem(
        question="¿Cuál es el pedido mínimo (MOQ) de Distribuidora Norte SA?",
        reference="100 unidades por línea.",
    ),
    EvalItem(
        question="¿A partir de qué monto una orden de compra requiere aprobación de un gerente?",
        reference="Cuando el monto total supera los 50,000 MXN.",
    ),
    EvalItem(
        question="¿Cuál es el tiempo de entrega (lead time) de Almacenes del Bajío?",
        reference="8 días hábiles.",
    ),
    EvalItem(
        question="¿Qué proveedor surte el Teclado mecánico TKL (INV-004)?",
        reference="Proveeduría Pacífico.",
    ),
    EvalItem(
        question="¿Cómo se calcula la cantidad a pedir cuando un producto cae bajo su punto de reorden?",
        reference=(
            "Se pide la cantidad que lleva el inventario hasta su nivel máximo "
            "(máximo menos on-hand), redondeada hacia arriba para respetar el MOQ "
            "del proveedor."
        ),
    ),
    EvalItem(
        question="¿Cuál es el límite de unidades por línea en una orden de compra?",
        reference="2000 unidades por línea.",
    ),
]
