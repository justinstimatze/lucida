from types import SimpleNamespace

from tools import llm_shape

TOOL = {"name": "classify_cell", "description": "d", "input_schema": {"type": "object"}}


def test_sonnet_55_gets_auto_choice_and_quiet_thinking():
    # Sonnet 5.5 returns a 400 for a forced tool_choice and for thinking "disabled".
    kw = llm_shape.tool_kwargs("claude-sonnet-5-5", TOOL)
    assert kw["tools"] == [TOOL]
    assert kw["tool_choice"] == {"type": "auto"}
    assert kw["thinking"] == {"type": "between_tools"}


def test_sonnet_56_gets_auto_choice_and_low_effort():
    # Sonnet 5.6 returns a 400 for thinking "disabled" and "between_tools".
    kw = llm_shape.tool_kwargs("claude-sonnet-5-6", TOOL)
    assert kw == {
        "tools": [TOOL],
        "tool_choice": {"type": "auto"},
        "output_config": {"effort": "low"},
    }
    assert llm_shape.max_tokens("claude-sonnet-5-6", 768) > 768 + 1024


def test_older_sonnet_keeps_the_forced_tool():
    kw = llm_shape.tool_kwargs("claude-sonnet-4-6", TOOL)
    assert kw == {"tools": [TOOL], "tool_choice": {"type": "tool", "name": "classify_cell"}}


def test_haiku_55_keeps_forced_tool_with_thinking_off():
    kw = llm_shape.tool_kwargs("claude-haiku-5-5", TOOL)
    assert kw["tool_choice"] == {"type": "tool", "name": "classify_cell"}
    assert kw["thinking"] == {"type": "disabled"}


def _resp(*types):
    return SimpleNamespace(
        content=[SimpleNamespace(type=t, name="classify_cell") for t in types],
        stop_reason="end_turn",
    )


def test_ensure_tool_use_retries_when_auto_skips_the_tool():
    replies = iter([_resp("text"), _resp("thinking", "tool_use")])
    calls = []

    def call():
        calls.append(1)
        return next(replies)

    got = llm_shape.ensure_tool_use(call, "classify_cell")
    assert len(calls) == 2
    assert [b.type for b in got.content] == ["thinking", "tool_use"]


def test_ensure_tool_use_returns_last_reply_after_attempts():
    calls = []

    def call():
        calls.append(1)
        return _resp("text")

    got = llm_shape.ensure_tool_use(call, "classify_cell", attempts=2)
    assert len(calls) == 2
    assert got.content[0].type == "text"


def _cut(*types):
    r = _resp(*types)
    r.stop_reason = "max_tokens"
    return r


def test_truncated_tool_call_is_retried():
    # A reply cut off at max_tokens still carries a tool_use block, but its
    # input is partial; the stage would KeyError on a missing field.
    replies = iter([_cut("text", "tool_use"), _resp("tool_use")])
    got = llm_shape.ensure_tool_use(lambda: next(replies), "classify_cell")
    assert got.stop_reason == "end_turn"


def test_truncated_after_attempts_drops_the_partial_tool_call():
    got = llm_shape.ensure_tool_use(lambda: _cut("text", "tool_use"), "classify_cell")
    assert [b.type for b in got.content] == ["text"]
    assert got.stop_reason == "max_tokens"


def test_auto_choice_models_get_output_headroom():
    # Under tool_choice auto, Sonnet 5.5 reasons in text before the call.
    assert llm_shape.max_tokens("claude-sonnet-5-5", 768) > 768 + 1024
    assert llm_shape.max_tokens("claude-sonnet-4-6", 768) == 768
