"""
Atlas agent service — a Strands agent with MCP access to the user's dashboard.

Runs as its own container on the internal Docker network. It publishes no ports:
the only way in is the FastAPI backend's /assistant proxy, which requires the
same Google-OAuth-issued JWT as the rest of the API. This service re-checks that
JWT independently (see auth.py).
"""
import asyncio
import json
import logging
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

import background
import server_browser
from auth import get_current_user
from questions import cancel_run, deliver
from runtime import MODEL_ID, stream_reply

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Atlas Agent")


class Message(BaseModel):
    role: str
    content: str


class Background(BaseModel):
    routine: str = Field("", max_length=200)
    approval: Literal["ask", "auto"] = "ask"
    trigger: str = Field("schedule", max_length=20)
    test: bool = False


class ChatRequest(BaseModel):
    messages: list[Message] = Field(..., min_length=1, max_length=60)
    # The API's durable run id. Answers to ask_user are routed back by it, so
    # without one the agent can stream but cannot pause to ask anything.
    run_id: str | None = None
    # The session's snapshot of the assistant's memory and system prompt,
    # taken by the API when the session started.
    memory: str | None = Field(None, max_length=50_000)
    system_prompt: str | None = Field(None, max_length=50_000)
    # Assistant settings → "Safer web access" (see web_fetch.py).
    safe_web: bool = False
    # The user spoke this and the reply will be read aloud.
    spoken: bool = False
    # Said to the corner mic with no screen to look at: speech is the whole reply.
    voice_only: bool = False
    # A routine running in the background (the inbox): {routine, approval:
    # "ask"|"auto", trigger}. With "ask", changes wait for the user's approval.
    background: Background | None = None
    # The Agents page: per-agent model, reasoning, prompt, skills and tool
    # policies, plus the user's own agents (agent_settings.py).
    agents: dict | None = None
    # Who answers: "atlas" or the id of one of the user's agents.
    agent: str | None = Field(None, max_length=60)


class AnswerRequest(BaseModel):
    question_id: str
    answer: str = Field(..., max_length=4000)


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL_ID}


@app.get("/browser/state")
async def browser_state(user: dict = Depends(get_current_user)):
    """The server browser's page and whether it's handed over (null when none is running)."""
    resp = await server_browser.view("GET", "/state")
    return resp.json() if resp is not None and resp.status_code == 200 else None


@app.get("/browser/frame")
async def browser_frame(user: dict = Depends(get_current_user)):
    resp = await server_browser.view("GET", "/frame")
    if resp is None or resp.status_code != 200:
        return Response(status_code=204)
    return Response(resp.content, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/browser/events")
async def browser_events(start: int = Query(-1, alias="from"), user: dict = Depends(get_current_user)):
    """The server browser's recording from event `from` (-1: the latest page), to replay live."""
    resp = await server_browser.view("GET", f"/events?from={start}")
    return resp.json() if resp is not None and resp.status_code == 200 else {"events": [], "next": 0}


@app.get("/browser/{name}")
async def browser_player(name: Literal["replay.js", "replay.css"], user: dict = Depends(get_current_user)):
    """rrweb's Replayer, which the chat uses to show the recording."""
    resp = await server_browser.view("GET", f"/{name}")
    if resp is None or resp.status_code != 200:
        raise HTTPException(404, "No browser is running.")
    return Response(resp.content, media_type=resp.headers.get("content-type", "text/plain"))


class Take(BaseModel):
    kind: str = Field(..., pattern="^(click|type|key|scroll|return|handoff)$")
    x: float = Field(0, ge=0, le=1)
    y: float = Field(0, ge=-1, le=1)
    text: str = Field("", max_length=500)
    key: str = Field("", max_length=20)


@app.post("/browser/take")
async def browser_take(take: Take, user: dict = Depends(get_current_user)):
    """Your tap or typing on a page Atlas handed over (refused before that)."""
    resp = await server_browser.view("POST", "/take", take.model_dump())
    if resp is None:
        raise HTTPException(409, "No browser is running.")
    if resp.status_code != 200:
        raise HTTPException(409, resp.json().get("error", "Couldn't."))
    return resp.json()


@app.post("/chat")
async def chat(req: ChatRequest, user: dict = Depends(get_current_user)):
    """Stream the assistant's reply as SSE.

    Events: {"type":"token","text":...} | {"type":"tool","name":...}
            | {"type":"error","message":...} | {"type":"done"}
    """
    messages = [m.model_dump() for m in req.messages]
    name = user.get("name") or ""

    async def events():
        try:
            async for kind, payload in stream_reply(messages, name, run_id=req.run_id, memory=req.memory,
                                                     system_prompt=req.system_prompt, safe_web=req.safe_web,
                                                     spoken=req.spoken, voice_only=req.voice_only,
                                                     background=req.background.model_dump() if req.background else None,
                                                     agents=req.agents, agent=req.agent):
                if kind == "progress":
                    # Already a full event dict (research_plan / research_done).
                    yield f"data: {json.dumps(payload)}\n\n"
                    continue
                key = {"token": "text", "tool": "name", "error": "message"}[kind]
                yield f"data: {json.dumps({'type': kind, key: payload})}\n\n"
        finally:
            # Any question still waiting can never be answered now.
            if req.run_id:
                cancel_run(req.run_id)
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/catalog")
async def catalog(user: dict = Depends(get_current_user)):
    """For the Agents page: the default model, the built-in prompts and the
    tools this service adds to each agent."""
    from agent_catalog import catalog as build
    return build()


@app.post("/runs/{run_id}/answer")
async def answer(run_id: str, req: AnswerRequest, user: dict = Depends(get_current_user)):
    """Deliver a user's answer to an ask_user call that is blocking a run.

    The run is still open on /chat and its agent is parked on a future; this
    resolves it so the agent continues with its context intact.
    """
    delivered = deliver(run_id, req.question_id, req.answer)
    return {"delivered": delivered}


# ── Background research (background.py) ──────────────────────────────────────

class ResearchRequest(BaseModel):
    objective: str = Field(..., min_length=1, max_length=4000)
    context: str = Field("", max_length=20_000)
    safe_web: bool = False
    agents: dict | None = None


class ResearchAnswer(BaseModel):
    question: int  # the ask event's seq
    approve: bool


def _found(session_id: str, fn, *args):
    try:
        return fn(session_id, *args)
    except KeyError:
        raise HTTPException(404, "No such research task.") from None
    except background.sessions.SessionError as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/research")
async def start_research(req: ResearchRequest, user: dict = Depends(get_current_user)):
    """Start a research task in the background, as a Woodwork session."""
    session_id = await asyncio.to_thread(background.start, req.objective, req.context, req.agents, req.safe_web)
    return {"id": session_id}


@app.get("/research/{session_id}")
async def research_status(session_id: str, after: int = -1, user: dict = Depends(get_current_user)):
    """Status, events after `after`, questions waiting, and the result when done."""
    return _found(session_id, background.view, after)


@app.get("/research/{session_id}/events")
async def research_events(session_id: str, after: int = -1, user: dict = Depends(get_current_user)):
    """The task's events as SSE, until it stops."""
    _found(session_id, background.view)
    events = (f"data: {json.dumps(e)}\n\n" for e in background.follow(session_id, after))
    return StreamingResponse(events, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/research/{session_id}/answer")
async def research_answer(session_id: str, req: ResearchAnswer, user: dict = Depends(get_current_user)):
    """Approve or refuse the tool call a task is waiting on."""
    await asyncio.to_thread(_found, session_id, background.answer, req.question, req.approve)
    return {"ok": True}


@app.delete("/research/{session_id}")
async def research_stop(session_id: str, user: dict = Depends(get_current_user)):
    await asyncio.to_thread(_found, session_id, background.stop)
    return {"ok": True}
