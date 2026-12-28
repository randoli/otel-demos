import asyncio

import pytest
from langchain_core.messages import AIMessage

from app.agent import MathAgent
from app.config import MAX_ITERATIONS
from tests.conftest import SPANS


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    async def ainvoke(self, messages):
        if len(self.replies) > 1:
            return self.replies.pop(0)
        return self.replies[0]


class FailingLLM:
    async def ainvoke(self, messages):
        raise RuntimeError("provider unavailable")


def usage(input_tokens, output_tokens, cache_read=0, cache_write=0):
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "input_token_details": {"cache_read": cache_read, "cache_creation": cache_write},
    }


def tool_reply(a, b, u=None):
    return AIMessage(
        content="",
        tool_calls=[{"name": "add", "args": {"a": a, "b": b}, "id": "c1", "type": "tool_call"}],
        usage_metadata=u or usage(100, 20),
    )


def text_reply(text, u):
    return AIMessage(content=text, usage_metadata=u)


def spans_named(prefix):
    return [s for s in SPANS.get_finished_spans() if s.name.startswith(prefix)]


def test_answer_after_one_tool_call_and_run_cost():
    llm = FakeLLM([tool_reply(3, 4), text_reply("3 plus 4 is 7.", usage(150, 12))])
    result = asyncio.run(MathAgent("What is 3 plus 4?", llm=llm).run())

    assert result.answer == "3 plus 4 is 7."
    assert len(result.iterations) == 2
    assert result.iterations[0].tool_calls[0].result == "7.0"

    run = spans_named("invoke_agent")[0]
    assert run.attributes["app.run.llm_calls"] == 2
    assert run.attributes["app.run.stop_reason"] == "answered"
    assert run.attributes["app.run.cost.usd"] == pytest.approx(0.00082)


def test_cache_tokens_are_priced_separately():
    llm = FakeLLM([text_reply("Done.", usage(1000, 100, cache_read=400, cache_write=100))])
    asyncio.run(MathAgent("hello", llm=llm).run())

    chat = spans_named("chat ")[0]
    assert chat.attributes["gen_ai.usage.input_tokens"] == 1000
    assert chat.attributes["gen_ai.usage.cache_read.input_tokens"] == 400
    assert chat.attributes["gen_ai.usage.cache_write.input_tokens"] == 100
    assert chat.attributes["app.llm.cost.usd"] == pytest.approx(0.00229)


def test_iteration_limit_stops_the_loop():
    llm = FakeLLM([tool_reply(1, 2)])
    result = asyncio.run(MathAgent("loop forever", llm=llm).run())

    assert result.answer.startswith("Stopped")
    run = spans_named("invoke_agent")[0]
    assert run.attributes["app.run.stop_reason"] == "iteration_limit"
    assert run.attributes["app.run.llm_calls"] == MAX_ITERATIONS


def test_model_error_is_recorded_and_raised():
    with pytest.raises(RuntimeError):
        asyncio.run(MathAgent("anything", llm=FailingLLM()).run())

    run = spans_named("invoke_agent")[0]
    assert run.attributes["app.run.stop_reason"] == "error"


def test_question_text_never_reaches_telemetry():
    question = "What is 3 plus 4 in a very distinctive sentence?"
    llm = FakeLLM([text_reply("7.", usage(50, 5))])
    asyncio.run(MathAgent(question, llm=llm).run())

    for span in SPANS.get_finished_spans():
        for value in span.attributes.values():
            assert question not in str(value)
