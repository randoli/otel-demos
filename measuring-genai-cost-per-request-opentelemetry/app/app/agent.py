import uuid
from dataclasses import dataclass, field

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from opentelemetry import metrics, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from app.config import API_KEY, MAX_ITERATIONS, MODEL_NAME, PRICING_FILE, PROVIDER
from app.pricing import call_cost, load_prices
from app.schemas import FinalAnswer, IterationRecord, ToolCallRecord
from app.tools import TOOLS

SYSTEM_PROMPT = (
    "You are a math assistant. Use the tools to do every calculation, one step at a time. "
    "When you have the final result, reply in one short natural-language sentence that states it."
)

TOOLS_BY_NAME = {t.name: t for t in TOOLS}

PRICES, PRICE_VERSION = load_prices(PRICING_FILE)
if MODEL_NAME not in PRICES:
    raise RuntimeError(f"model {MODEL_NAME} has no row in the price table {PRICING_FILE}")

tracer = trace.get_tracer("app")
meter = metrics.get_meter("app")

input_tokens_counter = meter.create_counter(
    "gen_ai.client.inference.usage.input_tokens",
    unit="{token}",
    description="Input tokens used by model calls, including cached input.",
)
output_tokens_counter = meter.create_counter(
    "gen_ai.client.inference.usage.output_tokens",
    unit="{token}",
    description="Output tokens used by model calls, including thinking tokens.",
)
llm_cost_counter = meter.create_counter(
    "app.llm.cost.usd",
    unit="",
    description="Cost in USD of model calls.",
)
tool_calls_counter = meter.create_counter(
    "app.tool.calls",
    unit="{call}",
    description="Tool calls, split by tool name and by whether the call failed.",
)
run_cost_histogram = meter.create_histogram(
    "app.run.cost.usd",
    unit="",
    description="Cost in USD of one agent run.",
)
run_calls_histogram = meter.create_histogram(
    "app.run.llm_calls",
    unit="{call}",
    description="Model calls made in one agent run.",
)


def build_llm():
    return ChatAnthropic(model=MODEL_NAME, api_key=API_KEY).bind_tools(TOOLS)


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def cache_write_tokens(details: dict) -> int:
    return (
        (details.get("cache_creation") or 0)
        + (details.get("ephemeral_5m_input_tokens") or 0)
        + (details.get("ephemeral_1h_input_tokens") or 0)
    )


def run_tool(call: dict) -> str:
    name = call["name"]
    with tracer.start_as_current_span(f"execute_tool {name}") as span:
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", name)
        tool = TOOLS_BY_NAME.get(name)
        if tool is None:
            result = f"Error: unknown tool {name}"
        else:
            try:
                result = str(tool.invoke(call["args"]))
            except Exception as exc:
                result = f"Error: {exc}"
        failed = result.startswith("Error")
        if failed:
            span.set_status(Status(StatusCode.ERROR, result))
            span.set_attribute("error.type", "tool_error")
        tool_calls_counter.add(1, {"gen_ai.tool.name": name, "app.tool.error": failed})
        return result


@dataclass
class AgentState:
    question: str
    messages: list[BaseMessage] = field(default_factory=list)
    iterations: list[IterationRecord] = field(default_factory=list)


class MathAgent:
    def __init__(self, question: str, llm=None):
        self.question = question
        self.run_id = str(uuid.uuid4())
        self.llm = llm if llm is not None else build_llm()
        self.state: AgentState | None = None
        self.iteration = 0
        self.cost_usd = 0.0
        self.stop_reason: str | None = None

    def build_state(self) -> AgentState:
        self.iteration = 0
        self.stop_reason = None
        self.state = AgentState(
            question=self.question,
            messages=[SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=self.question)],
        )
        return self.state

    async def model_call(self):
        with tracer.start_as_current_span(f"chat {MODEL_NAME}", kind=SpanKind.CLIENT) as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.provider.name", PROVIDER)
            span.set_attribute("gen_ai.request.model", MODEL_NAME)
            response = await self.llm.ainvoke(self.state.messages)

            usage = response.usage_metadata or {}
            details = usage.get("input_token_details") or {}
            total_input = usage.get("input_tokens", 0)
            output_tokens = usage.get("output_tokens", 0)
            cache_read = details.get("cache_read") or 0
            cache_write = cache_write_tokens(details)
            uncached_input = max(total_input - cache_read - cache_write, 0)

            cost = call_cost(PRICES[MODEL_NAME], uncached_input, output_tokens, cache_read, cache_write)
            self.cost_usd += cost

            span.set_attribute("gen_ai.usage.input_tokens", total_input)
            span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
            span.set_attribute("gen_ai.usage.cache_read.input_tokens", cache_read)
            span.set_attribute("gen_ai.usage.cache_write.input_tokens", cache_write)
            span.set_attribute("app.llm.cost.usd", cost)

            labels = {"gen_ai.request.model": MODEL_NAME}
            input_tokens_counter.add(total_input, labels)
            output_tokens_counter.add(output_tokens, labels)
            llm_cost_counter.add(cost, labels)
        return response

    async def step(self):
        self.iteration += 1
        response = await self.model_call()
        self.state.messages.append(response)
        record = IterationRecord(iteration=self.iteration, model_result=text_of(response.content))
        self.state.iterations.append(record)
        for call in response.tool_calls:
            result = run_tool(call)
            self.state.messages.append(ToolMessage(content=result, tool_call_id=call["id"]))
            record.tool_calls.append(ToolCallRecord(name=call["name"], args=call["args"], result=result))
        return response

    def should_stop(self, response) -> bool:
        return not response.tool_calls

    def final_answer(self, answer: str) -> FinalAnswer:
        return FinalAnswer(answer=answer, run_id=self.run_id, iterations=self.state.iterations)

    def record_run(self, span):
        span.set_attribute("app.run.llm_calls", self.iteration)
        span.set_attribute("app.run.cost.usd", self.cost_usd)
        span.set_attribute("app.run.stop_reason", self.stop_reason or "error")
        span.set_attribute("app.price.version", PRICE_VERSION)
        labels = {"app.run.stop_reason": self.stop_reason or "error"}
        run_cost_histogram.record(self.cost_usd, labels)
        run_calls_histogram.record(self.iteration, labels)

    async def run(self) -> FinalAnswer:
        self.build_state()
        with tracer.start_as_current_span("invoke_agent") as span:
            span.set_attribute("gen_ai.operation.name", "invoke_agent")
            try:
                while self.iteration < MAX_ITERATIONS:
                    response = await self.step()
                    if self.should_stop(response):
                        self.stop_reason = "answered"
                        return self.final_answer(self.state.iterations[-1].model_result)
                self.stop_reason = "iteration_limit"
                return self.final_answer("Stopped: iteration limit reached.")
            except Exception:
                self.stop_reason = "error"
                raise
            finally:
                self.record_run(span)
