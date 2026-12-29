"""
Atlas on Woodwork.

Atlas's agents are a Woodwork project, built in code from the Agents page's
settings on every run (D13): each agent's model, who it hands work to, its
limits (D10), and its handlers. The handlers are what Atlas used to write as
Strands hook classes:

  ask-<agent>   pipe  a tool set to "ask" waits for the user (D9)
  trace         hook  a finished tool call shows in the UI
  collect-urls  hook  safer web access: URLs in results may be opened next
  budget        pipe  a workflow step's allowance of browser actions
  truncate      pipe  huge tool results are cut (background research)

Strands agents get them through Woodwork's hooks (hooks() below). Background
research runs as a real Woodwork session (start_session, background.py).

Woodwork calls handlers on threads of its own, so what a handler needs from
its run (where progress goes, who answers an ask) is kept here by session id.
"""
import asyncio
import contextlib
import contextvars
import json
import os
import re
import threading
import uuid
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import strands.hooks
from strands.hooks import HookEvent

# Woodwork's Strands adapter registers for AfterToolsEvent, which is newer than
# the Strands Atlas pins. Atlas has no after_tool_batch handlers, so a stand-in
# that never fires is enough until Strands is upgraded.
if not hasattr(strands.hooks, "AfterToolsEvent"):
    class AfterToolsEvent(HookEvent):
        pass

    strands.hooks.AfterToolsEvent = AfterToolsEvent

from woodwork import Agent, Project, Result, hook, pipe  # noqa: E402
from woodwork import sessions  # noqa: E402
from woodwork.adapters.strands import WoodworkHooks  # noqa: E402
from woodwork.sessions import registry  # noqa: E402

import agent_settings as agents_cfg  # noqa: E402
import progress  # noqa: E402
import web_fetch  # noqa: E402
from questions import request_approval  # noqa: E402
from tool_trace import MAX_DETAIL_CHARS  # noqa: E402


def root() -> Path:
    """Where Woodwork keeps Atlas's event logs and session instructions."""
    path = Path(os.getenv("ATLAS_WOODWORK_ROOT") or registry.home() / "atlas")
    path.mkdir(parents=True, exist_ok=True)
    return path


def name_of(agent_id: str) -> str:
    """An Atlas agent id as a Woodwork agent name."""
    name = re.sub(r"[^a-z0-9_-]+", "-", (agent_id or "").lower()).strip("-")
    return name if re.match(r"[a-z]", name) else f"agent-{name}"


# ── What a run's handlers need ───────────────────────────────────────────────

@dataclass
class Run:
    label: str = "Atlas"                    # who's asking, on the approve card
    trace: Callable | None = None           # builds the UI event for a finished tool call
    emit: Callable = lambda event: None
    background: bool = False                # a routine: nobody to ask
    dashboard: frozenset = frozenset()      # tools the dashboard itself queues for approval
    allowed: set | None = None              # safer web access's seen URLs
    budget: int | None = None
    used: int = 0
    approver: Callable | None = None        # (tool, args, label) -> True/False/None
    asks: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def ask(self, question: str) -> bool | None:
        """Woodwork's asker: the approve card in the chat, if there is one."""
        tool, args = self.asks.get(question, (None, {}))
        if tool is None or self.approver is None:
            return None
        return self.approver(tool, args, self.label)


RUNS: dict[str, Run] = {}

_approver: contextvars.ContextVar = contextvars.ContextVar("atlas_approver", default=None)


def set_approver(fn: Callable | None) -> None:
    _approver.set(fn)


def approver(loop: asyncio.AbstractEventLoop) -> Callable:
    """Ask in the chat (questions.request_approval on the request's loop). An
    ask blocks the agent's thread until the user answers, which is why agents
    run on a thread of their own (runtime.py)."""

    def ask(tool: str, args: dict, label: str) -> bool | None:
        if progress._on(loop):
            return None  # waiting here would stop the loop that delivers the answer
        future = asyncio.run_coroutine_threadsafe(request_approval(tool, args, label), loop)
        try:
            return future.result()
        except (Exception, asyncio.CancelledError):  # the chat went away
            return None

    return ask


# ── Handlers ─────────────────────────────────────────────────────────────────

def _run(event) -> Run:
    return RUNS.get(event.session.id) or Run()


def approve(event):
    """A tool set to "ask": check with the user first. In a routine nobody is
    there: dashboard tools become inbox suggestions (the dashboard does that),
    anything else is refused."""
    run, tool = _run(event), event.tool
    if run.background:
        if tool.name in run.dashboard:
            return None
        return Result.deny(f"{tool.name} needs the user's approval, and this is a background run with "
                           "nobody to ask. Don't use it; mention in your summary what you would have done.")
    args = json.dumps(tool.input, sort_keys=True, default=str)
    question = f"{run.label} wants to use {tool.name} with {args[:500]}"
    run.asks[question] = (tool.name, tool.input)
    return Result.ask(question)


def trace(event):
    """Show a finished tool call in the UI, in the run's own shape."""
    run, tool = _run(event), event.tool
    if run.trace is None:
        return
    failed = event.event == "tool_failed"
    payload = run.trace(tool_use_id=tool.id, name=tool.name, args=tool.input,
                        status="error" if failed else "success",
                        output=((tool.error if failed else tool.output) or "")[:MAX_DETAIL_CHARS])
    if payload:
        run.emit(payload)


def collect_urls(event):
    """URLs in search results and opened pages may be opened next."""
    web_fetch.allow_urls_into(_run(event).allowed, event.tool.output or "")


LOOKING = {"browser_snapshot", "browser_screenshot"}


def budget(event):
    """Stop a model step after its allowance of browser actions (looking is free)."""
    run = _run(event)
    if run.budget is None or event.tool.name in LOOKING:
        return None
    with run.lock:
        run.used += 1
        over = run.used > run.budget
    if over:
        return Result.deny("Out of actions for this step. Stop now and report DONE or FAILED.")
    return None


TRUNCATE_AT = 20_000


def truncate(event):
    """Keep a huge web page from flooding the context."""
    text = event.tool.output or ""
    if len(text) > TRUNCATE_AT:
        return Result.replace_output(text[:TRUNCATE_AT] + f"\n[cut off {len(text) - TRUNCATE_AT} characters]")
    return None


TRACE = hook(on="after_tool", name="trace")(trace)
TRACE_FAILED = hook(on="tool_failed", name="trace-failed")(trace)
COLLECT_URLS = hook(on="after_tool", match="|".join(sorted(web_fetch.URL_SOURCES)), name="collect-urls")(collect_urls)
BUDGET = pipe(on="before_tool", uses=["deny"], name="budget")(budget)
TRUNCATE = pipe(on="after_tool", uses=["modify"], name="truncate")(truncate)


def _asks(name: str, cfg: dict):
    match = "|".join(sorted(agents_cfg.ask_names(cfg)))
    return pipe(on="before_tool", match=match, uses=["ask", "deny"], name=f"ask-{name}")(approve)


# ── The project ──────────────────────────────────────────────────────────────

def project(settings: dict | None = None):
    """Atlas's agents as Woodwork IR, from the Agents page's settings (the
    current run's, by default)."""
    from coding import CODING_TIMEOUT
    from research import MAX_CONCURRENT, SUBAGENT_TIMEOUT

    s = agents_cfg.all_settings() if settings is None else settings or {}
    customs = agents_cfg.custom_agents(s)
    known = {"researcher", "coder", *(name_of(a["id"]) for a in customs)}
    web = [TRACE, TRACE_FAILED, COLLECT_URLS]

    def model(cfg: dict) -> str:
        return f"openai:{cfg.get('model') or agents_cfg.DEFAULT_MODEL}"

    def team(cfg: dict, agent_id: str) -> list[str]:
        names = [x if x in ("researcher", "coder") else name_of(x)
                 for x in agents_cfg.subagents_for(cfg, agent_id, customs)]
        return [n for n in dict.fromkeys(names) if n in known and n != name_of(agent_id)]

    atlas, researcher, coder = (s.get(k) or {} for k in ("atlas", "researcher", "coder"))
    agents = [
        Agent("atlas", harness="strands", model=model(atlas), description="Your assistant",
              handlers=[_asks("atlas", atlas), *web], delegates=team(atlas, "atlas")),
        Agent("researcher", harness="strands", model=model(researcher),
              description="Investigates one area in depth and reports with sources",
              handlers=[_asks("researcher", researcher), *web],
              max_concurrent=MAX_CONCURRENT, timeout=SUBAGENT_TIMEOUT),
        Agent("coder", harness="strands", model=model(coder),
              description="Changes code in a sandbox and opens a draft pull request",
              handlers=[_asks("coder", coder), TRACE, TRACE_FAILED],
              max_concurrent=1, timeout=CODING_TIMEOUT),
        Agent("workflow-step", harness="strands", model=model(atlas), handlers=[BUDGET]),
        *(Agent(name_of(a["id"]), harness="strands", model=model(a), description=a.get("description") or "",
                handlers=[_asks(name_of(a["id"]), a), *web], delegates=team(a, a["id"]))
          for a in customs),
    ]
    return Project(*agents).to_ir()


# ── Strands agents in this process ───────────────────────────────────────────

def hooks(agent: str, *, label: str = "Atlas", trace: Callable | None = None, dashboard=(),
          budget: int | None = None, ir=None) -> WoodworkHooks:
    """Woodwork's hooks for a Strands agent Atlas builds itself: the agent's
    handlers run on its tool calls. What they need from this run is captured
    now, while its context is current."""
    run = Run(label=label, trace=trace, emit=progress.emitter(), background=agents_cfg.in_background(),
              dashboard=frozenset(dashboard), allowed=web_fetch.allowed_set(), budget=budget,
              approver=_approver.get())
    h = WoodworkHooks(ir or project(), agent, root(), f"{agent}-{uuid.uuid4().hex[:12]}")
    RUNS[h.session.id] = run
    weakref.finalize(h, RUNS.pop, h.session.id, None)
    h.asker = run.ask
    return h


_limits: dict[str, threading.BoundedSemaphore] = {}
_limits_lock = threading.Lock()


@contextlib.asynccontextmanager
async def limit(ir, agent: str):
    """At most the agent's max_concurrent at once (D10), across every run.
    Each chat has its own event loop, so this can't be an asyncio.Semaphore."""
    n = ir.agents[agent].max_concurrent
    if n is None:
        yield
        return
    with _limits_lock:
        slots = _limits.setdefault(f"{agent}/{n}", threading.BoundedSemaphore(n))
    while not slots.acquire(blocking=False):
        await asyncio.sleep(0.1)
    try:
        yield
    finally:
        slots.release()


# ── Sessions ─────────────────────────────────────────────────────────────────

# Woodwork builds a session's tools from refs (python:module:name), so tools
# made for one run (bound to its settings and allowed URLs) are offered here
# while it starts: python:ww:<agent>__<tool> resolves through __getattr__.
_offered: dict[str, Any] = {}
_offering: dict[str, threading.Lock] = {}


def __getattr__(name: str) -> Any:
    try:
        return _offered[name]
    except KeyError:
        raise AttributeError(name) from None


def start_session(ir, agent: str, tools: list, prompt: str, **options) -> sessions.Session:
    """sessions.start, with this run's tools and system prompt."""
    prefix = agent.replace("-", "_")
    keys = {f"{prefix}__{agents_cfg.tool_name(t)}": t for t in tools}
    folder = root() / "instructions"
    folder.mkdir(exist_ok=True)
    instructions = folder / f"{uuid.uuid4().hex}.md"
    instructions.write_text(prompt)
    spec = ir.agents[agent].model_copy(update={
        "tools": [f"python:ww:{k}" for k in keys],
        "instructions": [str(instructions.relative_to(root()))],
    })
    ir = ir.model_copy(update={"agents": {**ir.agents, agent: spec}})
    with _limits_lock:
        lock = _offering.setdefault(agent, threading.Lock())
    with lock:  # held while waiting for a slot, so a later start can't swap the tools
        _offered.update(keys)
        try:
            return sessions.start(agent, project=ir, root=root(), **options)
        finally:
            for k in keys:
                _offered.pop(k, None)
            instructions.unlink(missing_ok=True)
