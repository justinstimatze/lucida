"""Per-model request shaping for lucida's single-tool stages.

Every stage asks for its answer through one named tool. Models differ in
what that request may contain:

- Sonnet 5.6, Sonnet 5.5 and Opus 5.5 return a 400 for a forced ``tool_choice``, so they
  get ``auto`` and the stage checks that the tool was called
  (``ensure_tool_use``).
- The 5.x models run adaptive thinking when ``thinking`` is left out, which
  spends the small ``max_tokens`` budgets these stages use. Sonnet 5.5 takes
  ``between_tools`` (``disabled`` is a 400 there); Haiku 5.5 and Sonnet 5
  take ``disabled``. Sonnet 5.6 returns a 400 for both, so it runs at low
  effort instead.
- Under ``auto``, Sonnet 5.5 still writes up to ~500 tokens of reasoning as
  text before the tool call, which overran the 768/1024 budgets of the
  evaluators and cut the tool input short. ``max_tokens`` adds headroom for
  those models, and ``ensure_tool_use`` retries a reply cut off at the cap.
- Older models get the request they always had.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_NO_FORCED_TOOL = (
    "claude-sonnet-5-6",
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
)


def _thinking(model: str) -> dict[str, str] | None:
    if model.startswith("claude-sonnet-5-6"):
        return None  # low effort instead, set in tool_kwargs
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
    if model.startswith("claude-sonnet-5-6"):
        kw["output_config"] = {"effort": "low"}
    return kw


# Covers the text Sonnet 5.5 writes before its tool call under ``auto``.
_AUTO_HEADROOM = 2048


def max_tokens(model: str, n: int) -> int:
    """The ``max_tokens`` for a stage whose answer needs ``n`` tokens."""
    return n + _AUTO_HEADROOM if model.startswith(_NO_FORCED_TOOL) else n


def _has_tool_use(response: Any, tool_name: str) -> bool:
    return any(
        getattr(b, "type", None) == "tool_use" and getattr(b, "name", None) == tool_name
        for b in response.content
    )


def ensure_tool_use(call: Callable[[], Any], tool_name: str, attempts: int = 2) -> Any:
    """Run ``call`` until its reply calls ``tool_name``, up to ``attempts`` times.

    With ``tool_choice: auto`` the model may answer in text instead, and a
    reply stopped at ``max_tokens`` carries a tool call whose input is cut
    off. Both are retried. If every attempt fails, a cut-off tool call is
    dropped from the reply, so the stage's own "no tool_use block" error
    fires (with ``stop_reason=max_tokens``) instead of a KeyError on a
    missing field.
    """

    def ok(r: Any) -> bool:
        return _has_tool_use(r, tool_name) and getattr(r, "stop_reason", None) != "max_tokens"

    response = call()
    for _ in range(attempts - 1):
        if ok(response):
            break
        response = call()
    if getattr(response, "stop_reason", None) == "max_tokens":
        response.content = [b for b in response.content if getattr(b, "type", None) != "tool_use"]
    return response
