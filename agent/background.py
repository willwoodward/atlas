"""
Background research: a research task that runs on its own, as a Woodwork session.

Unlike delegate_research, nobody waits on it. It's started over the API
(POST /research), runs in this container, and is looked at later:

    start ──► the researcher session works ──► its log is the progress
                 │ a tool set to "ask"           (GET /research/{id},
                 ▼                                /research/{id}/events)
              status "waiting", an ask event ──► POST /research/{id}/answer
                 │
                 ▼
              the reply ──► "result", and the session stops

It's the same `researcher` agent as delegate_research's (ww.py), with the
same prompt, tools, limits and policies from the Agents page.
"""
import logging
import threading

from strands_tools import tavily
from woodwork import sessions

import agent_settings as agents_cfg
import research
import web_fetch
import ww
from tool_trace import summarise_args

log = logging.getLogger("atlas.agent.background")

AGENT = "researcher"


def start(objective: str, context: str = "", agents: dict | None = None, safe_web: bool = False,
          model=None) -> str:
    """Start researching; returns the session id. Blocks while the researcher
    is at its max_concurrent, so call it off the event loop."""
    agents_cfg.set_settings(agents)
    cfg = agents_cfg.settings(AGENT)
    allowed = web_fetch.begin_run([objective, context], safe=safe_web)
    web = web_fetch.bound_tools(allowed) if safe_web else web_fetch.web_tools(include_extract=True)
    tools = agents_cfg.allowed([tavily.tavily_search, *web], cfg)
    prompt, tools = agents_cfg.with_skills(research.researcher_prompt(objective, context, cfg), tools, cfg)

    ir = ww.project(agents)
    spec = ir.agents[AGENT]
    # Whole web pages go to the model, so cut them down (the researcher in a
    # chat has a conversation manager for that, which a session can't take).
    ir = ir.model_copy(update={
        "handlers": {**ir.handlers, "truncate": ww.TRUNCATE.ir},
        "agents": {**ir.agents, AGENT: spec.model_copy(update={"handlers": [*spec.handlers, "truncate"]})},
    })
    session = ww.start_session(ir, AGENT, tools, prompt, model=model or research._subagent_model())
    ww.RUNS[session.id] = ww.Run(label="Researcher", allowed=allowed)
    turn = session.send(research.BEGIN)
    threading.Thread(target=_finish, args=(session, turn), daemon=True, name=f"research-{session.id}").start()
    log.info("Background research %s started", session.id)
    return session.id


def _finish(session: sessions.Session, turn: int) -> None:
    """One task, one turn: stop the session when it's done. Its log stays."""
    try:
        session.wait(turn)
    except Exception:
        pass  # the log says what happened
    finally:
        try:
            session.stop()
        except sessions.SessionError:
            pass
        ww.RUNS.pop(session.id, None)


def _session(session_id: str) -> sessions.Session:
    s = sessions.get(session_id)  # KeyError if there's no such session
    if s.record.agent != AGENT:
        raise KeyError(session_id)
    return s


def _event(e: dict) -> dict | None:
    """A session log event as Atlas shows it, or None for ones it doesn't."""
    kind, seq = e["type"], e["seq"]
    if kind == "status":
        return {"seq": seq, "type": "status", "status": e["status"]}
    if kind == "tool":
        return {"seq": seq, "type": "tool", "tool": e["name"], "detail": summarise_args(e.get("input"))}
    if kind == "ask":
        return {"seq": seq, "type": "ask", "question": e["question"]}
    if kind == "answer":
        return {"seq": seq, "type": "answer", "question": e["id"], "approve": e["approve"]}
    if kind == "turn":
        if e["outcome"] == "done":
            return {"seq": seq, "type": "done", "result": e.get("reply", "")}
        return {"seq": seq, "type": "failed", "outcome": e["outcome"], "error": e.get("error", "")}
    if kind == "error":
        return {"seq": seq, "type": "failed", "outcome": "error", "error": e.get("error", "")}
    return None


def view(session_id: str, after: int = -1) -> dict:
    """Where a task is: its status, events after `after`, any question waiting
    for an answer, and the result once there is one."""
    s = _session(session_id)
    events = [x for x in map(_event, s.events()) if x]
    answered = {x["question"] for x in events if x["type"] == "answer"}
    end = next((x for x in reversed(events) if x["type"] in ("done", "failed")), None)
    return {
        "id": s.id,
        "status": s.status,
        "events": [x for x in events if x["seq"] > after],
        "waiting": [x for x in events if x["type"] == "ask" and x["seq"] not in answered],
        "result": end.get("result") if end else None,
        "error": end.get("error") if end and end["type"] == "failed" else None,
    }


def follow(session_id: str, after: int = -1):
    """Events as they happen, until the session stops."""
    for e in _session(session_id).events(after=after, follow=True):
        if (x := _event(e)) is not None:
            yield x


def answer(session_id: str, question: int, approve: bool) -> None:
    _session(session_id).answer(question, approve)


def stop(session_id: str) -> None:
    _session(session_id).stop()
