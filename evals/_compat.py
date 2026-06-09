"""
Compatibility shim: let RAGAS 0.3 import under langchain-community 0.4.

RAGAS 0.3.1 eagerly imports Vertex AI model classes that langchain-community
0.4 removed (`chat_models.vertexai.ChatVertexAI`, `llms.VertexAI`). We never use
Vertex — our judge runs on local Ollama — so we register harmless stubs *before*
importing ragas. Import this module first.
"""

from __future__ import annotations

import sys
import types


class _VertexStub:  # pragma: no cover - never instantiated
    def __init__(self, *args, **kwargs):
        raise RuntimeError("Vertex AI no está disponible (stub de compatibilidad).")


def install() -> None:
    name = "langchain_community.chat_models.vertexai"
    if name not in sys.modules:
        mod = types.ModuleType(name)
        mod.ChatVertexAI = _VertexStub
        sys.modules[name] = mod

    try:
        import langchain_community.llms as _llms

        if not hasattr(_llms, "VertexAI"):
            _llms.VertexAI = _VertexStub
    except Exception:  # noqa: BLE001 - if llms package shape changes, ignore
        pass


install()
