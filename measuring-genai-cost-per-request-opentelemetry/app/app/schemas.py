from pydantic import BaseModel, Field


class ToolCallRecord(BaseModel):
    name: str
    args: dict
    result: str


class IterationRecord(BaseModel):
    iteration: int
    model_result: str
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class FinalAnswer(BaseModel):
    answer: str
    run_id: str
    iterations: list[IterationRecord]
