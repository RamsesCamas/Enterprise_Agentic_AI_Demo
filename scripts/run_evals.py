"""
Phase 5 gate: RAGAS evaluation of the RAG layer, judged by the local model.

Pipeline: for each labeled question, retrieve hybrid contexts + generate an
answer, then score with RAGAS:
  - faithfulness        (¿la respuesta se apoya en el contexto?)
  - answer_relevancy    (¿responde a la pregunta?)
  - context_precision   (¿el contexto recuperado es pertinente?)
  - context_recall      (¿el contexto cubre la respuesta de referencia?)

Judge LLM + embeddings run on Ollama — no paid API. The judge is a small local
model, so treat absolute numbers as directional, not as a leaderboard.

Run with:  uv run python -m scripts.run_evals
"""

from __future__ import annotations

import evals._compat  # noqa: F401  (must precede ragas import)

import sys

from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from ragas import EvaluationDataset, SingleTurnSample, evaluate
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import (
    answer_relevancy,
    context_precision,
    context_recall,
    faithfulness,
)
from ragas.run_config import RunConfig
from rich.console import Console
from rich.table import Table

from core.config import get_settings
from evals.dataset import EVAL_SET
from evals.rag_answer import rag_answer


console = Console()

METRICS = [faithfulness, answer_relevancy, context_precision, context_recall]


def _judge_llm() -> LangchainLLMWrapper:
    s = get_settings().openai
    return LangchainLLMWrapper(
        ChatOpenAI(
            model=s.model_reasoning,
            base_url=s.base_url,
            api_key=s.api_key,
            temperature=0.0,
            extra_body={"reasoning_effort": "none"},
        )
    )


def _judge_embeddings() -> LangchainEmbeddingsWrapper:
    s = get_settings().openai
    return LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(
            model=s.embed_model,
            base_url=s.base_url,
            api_key=s.api_key,
            check_embedding_ctx_length=False,
        )
    )


def main() -> int:
    console.print(
        f"[bold]Generando respuestas RAG[/bold] para {len(EVAL_SET)} preguntas "
        f"(recuperación híbrida + modelo local) ..."
    )

    samples: list[SingleTurnSample] = []
    for item in EVAL_SET:
        answer, contexts = rag_answer(item.question)
        samples.append(
            SingleTurnSample(
                user_input=item.question,
                retrieved_contexts=contexts,
                response=answer,
                reference=item.reference,
            )
        )
    dataset = EvaluationDataset(samples=samples)

    console.print("[bold]Evaluando con RAGAS[/bold] (juez = modelo local, puede tardar) ...")
    try:
        result = evaluate(
            dataset=dataset,
            metrics=METRICS,
            llm=_judge_llm(),
            embeddings=_judge_embeddings(),
            run_config=RunConfig(max_workers=2, timeout=180),
            show_progress=True,
        )
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]✗[/red] RAGAS falló: {e}")
        return 1

    df = result.to_pandas()
    metric_cols = [c for c in df.columns if c in {m.name for m in METRICS}]

    table = Table(title="RAGAS — métricas promedio (juez local)")
    table.add_column("Métrica")
    table.add_column("Promedio", justify="right")
    for col in metric_cols:
        mean = df[col].dropna().mean()
        val = f"{mean:.3f}" if mean == mean else "n/a"  # NaN-safe
        table.add_row(col, val)
    console.print(table)

    # Per-question detail for the demo.
    detail = Table(title="Detalle por pregunta")
    detail.add_column("Pregunta", overflow="fold", max_width=42)
    for col in metric_cols:
        detail.add_column(col[:10], justify="right")
    for _, row in df.iterrows():
        cells = [str(row["user_input"])[:42]]
        for col in metric_cols:
            v = row[col]
            cells.append(f"{v:.2f}" if v == v else "—")
        detail.add_row(*cells)
    console.print(detail)

    console.print("[bold green]✓ Evals RAGAS completados.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
