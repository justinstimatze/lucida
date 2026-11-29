"""Per-model request shaping for lucida's single-tool stages.

Every stage asks for its answer through one named tool. Models differ in
what that request may contain:

- Sonnet 5.5 and Opus 5.5 return a 400 for a forced ``tool_choice``, so they
  get ``auto`` and the stage checks that the tool was called
  (``ensure_tool_use``).
- The 5.x models run adaptive thinking when ``thinking`` is left out, which
  spends the small ``max_tokens`` budgets these stages use. Sonnet 5.5 turns
  it off with ``between_tools`` (``disabled`` is a 400 there); Haiku 5.5 and
  Sonnet 5 take ``disabled``.
- Older models get the request they always had.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_NO_FORCED_TOOL = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-1", "claude-fable-5-2")


def _thinking(model: str) -> dict[str, str] | None:
    if model.startswith("claude-sonnet-5-5"):
        return {"type": "between_tools"}
    if model.startswith(("claude-haiku-5-5", "claude-sonnet-5")):
        return {"type": "disabled"}
    return None


def tool_kwargs(model: str, tool: dict[str, Any]) -> dict[str, Any]:
    """``messages.create`` kwargs that make ``model`` answer through ``tool``."""
    if model.startswith(_NO_FORCED_TOOL):
        choice: dict[str, Any] = {"type": "auto"}
    else:
        choice = {"type": "tool", "name": tool["name"]}
    kw: dict[str, Any] = {"tools": [tool], "tool_choice": choice}
    thinking = _thinking(model)
    if thinking is not None:
        kw["thinking"] = thinking
    return kw


def _has_tool_use(response: Any, tool_name: str) -> bool:
    return any(
        getattr(b, "type", None) == "tool_use" and getattr(b, "name", None) == tool_name
        for b in response.content
    )


def ensure_tool_use(call: Callable[[], Any], tool_name: str, attempts: int = 2) -> Any:
    """Run ``call`` until its reply calls ``tool_name``, up to ``attempts`` times.

    With ``tool_choice: auto`` the model may answer in text instead. The
    stage's own "no tool_use block" error still fires if every attempt does.
    """
    response = call()
    for _ in range(attempts - 1):
        if _has_tool_use(response, tool_name):
            break
        response = call()
    return response
