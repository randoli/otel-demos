from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.telemetry import setup_telemetry

setup_telemetry()

from app.agent import MathAgent  # noqa: E402
from app.schemas import FinalAnswer  # noqa: E402

app = FastAPI(title="Math agent")


class AskRequest(BaseModel):
    question: str


@app.post("/ask", response_model=FinalAnswer)
async def ask(body: AskRequest):
    if not body.question.strip():
        raise HTTPException(status_code=400, detail="question is empty")
    try:
        return await MathAgent(body.question.strip()).run()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"model call failed: {exc}")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
