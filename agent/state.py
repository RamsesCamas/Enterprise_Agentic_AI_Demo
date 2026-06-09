"""
Shared agent state for the LangGraph graph.

Defined forward-looking (matching the full design in CLAUDE.md §5) but with
optional fields so each phase populates only what it needs:
  - Phase 2 uses `messages` + `request` + `retrieved_policies`.
  - Phase 3 adds `proposed_action` / `human_decision` / `result`.
  - Phase 4 adds `decision` / `risk_flags`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph.message import add_messages

from rag.models import PolicyChunk


class AgentState(TypedDict, total=False):
    # Conversation transcript; `add_messages` reducer appends across nodes.
    messages: Annotated[list[Any], add_messages]
    request: str
    retrieved_policies: list[PolicyChunk]
    proposed_action: dict[str, Any] | None
    decision: Literal["informational", "reorder", "escalate", "blocked"]
    risk_flags: list[str]
    injection_detected: bool
    human_decision: Literal["pending", "approved", "rejected"] | None
    result: str | None
