"""
Atlas on Woodwork (ww.py, background.py): the Agents page as Woodwork IR,
background research as a Woodwork session (progress, approval, result), the
coder one at a time, and a chat asking before an "ask" tool.

No model is called: Woodwork's scripted model plays the agent's turns.
"""
import asyncio
import time
from types import SimpleNamespace

import pytest
from strands import tool
from woodwork.testing import scripted_model

import agent_settings as s
import background
from test_coding_revision import _run, stub  # noqa: F401 (stub is a fixture)
import questions
import ww


def _until(check, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if out := check():
            return out
        time.sleep(0.05)
    raise AssertionError("timed out waiting")


class TestSettingsAsIR:
    """D13: the Agents page's settings become a Woodwork project on every run."""

    SETTINGS = {
        "atlas": {"model": "gpt-x", "tools": {"delete_todo": "ask"}, "subagents": ["researcher", "analyst"]},
        "researcher": {"tools": {"web_read": "ask"}},
        "custom": [{"id": "analyst", "name": "Analyst", "description": "Money questions", "model": "gpt-y",
                    "tools": {"add_todo": "ask"}, "subagents": ["researcher"]}],
    }

    def test_agents_models_and_who_hands_work_to_whom(self):
        ir = ww.project(self.SETTINGS)
        assert set(ir.agents) == {"atlas", "researcher", "coder", "workflow-step", "analyst"}
        assert {a.harness for a in ir.agents.values()} == {"strands"}
        assert ir.agents["atlas"].model == "openai:gpt-x" and ir.agents["analyst"].model == "openai:gpt-y"
        assert ir.agents["researcher"].model == f"openai:{s.DEFAULT_MODEL}"
        assert ir.agents["atlas"].delegates == ["researcher", "analyst"]
        assert ir.agents["analyst"].delegates == ["researcher"]
        assert ir.agents["analyst"].description == "Money questions"

    def test_ask_policies_are_pipes(self):
        ir = ww.project(self.SETTINGS)
        asks = {name: set(h.match.split("|")) for name, h in ir.handlers.items() if name.startswith("ask-")}
        assert "delete_todo" in asks["ask-atlas"] and "add_todo" in asks["ask-analyst"]
        assert {"http_request", "tavily_extract", "fetch_page", "extract_pages"} <= asks["ask-researcher"]
        assert ir.handlers["ask-atlas"].run == "python:ww:approve"
        assert "ask-analyst" in ir.agents["analyst"].handlers and "trace" in ir.agents["analyst"].handlers

    def test_limits(self):
        """D10: the coder one at a time; researchers bounded and timed out."""
        import research
        ir = ww.project({})
        assert ir.agents["coder"].max_concurrent == 1
        assert ir.agents["researcher"].max_concurrent == research.MAX_CONCURRENT
        assert ir.agents["researcher"].timeout == research.SUBAGENT_TIMEOUT
        assert ir.handlers["budget"].on == "before_tool" and ir.agents["workflow-step"].handlers == ["budget"]

    def test_no_settings_is_atlas_s_old_team(self):
        ir = ww.project({"custom": [{"id": "Trip Planner!", "name": "Trips"}]})
        assert "trip-planner" in ir.agents
        assert ir.agents["atlas"].delegates == ["researcher", "coder", "trip-planner"]

    def test_it_is_valid_woodwork(self):
        from woodwork.ir.validate import errors, validate
        assert errors(validate(ww.project(self.SETTINGS))) == []


@pytest.fixture
def search(monkeypatch):
    """A web search that records its queries, in place of Tavily."""
    searched = []

    @tool(name="tavily_search")
    def fake_search(query: str) -> str:
        """Search the web.

        Args:
            query: What to look for.
        """
        searched.append(query)
        return '{"results": [{"url": "https://ferries.example/times", "content": "Hourly from 7am."}]}'

    monkeypatch.setattr(background, "tavily", SimpleNamespace(tavily_search=fake_search))
    return searched


# The researcher may only search once the user says so.
ASK_TO_SEARCH = {"researcher": {"tools": {"tavily_search": "ask", "web_read": "off"}}}


class TestBackgroundResearch:
    """Start a task, watch it from the session log, approve its tool, pick up the result."""

    def test_start_progress_approve_result(self, search):
        model = scripted_model({"tool": "tavily_search", "input": {"query": "Dublin Holyhead ferry times"}},
                               "Ferries leave hourly from 7am [times](https://ferries.example/times).\n\n"
                               "Sources: https://ferries.example/times")
        task = background.start("When do ferries leave Dublin for Holyhead?", "Travelling Friday",
                                agents=ASK_TO_SEARCH, model=model)

        # It asks before the search, and waits.
        view = _until(lambda: (v := background.view(task))["waiting"] and v)
        assert view["status"] == "waiting" and view["result"] is None
        [ask] = view["waiting"]
        assert "tavily_search" in ask["question"] and "Dublin Holyhead ferry times" in ask["question"]
        assert search == []

        background.answer(task, ask["seq"], True)
        done = _until(lambda: (v := background.view(task))["result"] and v)
        assert done["result"].startswith("Ferries leave hourly") and done["error"] is None
        assert search == ["Dublin Holyhead ferry times"]

        # The progress, from the session's log.
        kinds = [e["type"] for e in done["events"]]
        assert kinds.index("ask") < kinds.index("answer") < kinds.index("done")
        assert {"type": "tool", "tool": "tavily_search", "detail": "Dublin Holyhead ferry times"}.items() <= next(
            e for e in done["events"] if e["type"] == "tool").items()
        assert done["waiting"] == []

        # The researcher's prompt, with this task's objective, was its system prompt.
        assert "When do ferries leave Dublin for Holyhead?" in model.system_prompt
        assert "Travelling Friday" in model.system_prompt

        # One task, one turn: the session stops by itself, and its log stays.
        _until(lambda: background.view(task)["status"] == "stopped")
        assert background.view(task, after=done["events"][-1]["seq"])["events"] == []

    def test_saying_no_skips_the_tool(self, search):
        model = scripted_model({"tool": "tavily_search", "input": {"query": "ferries"}},
                               "I couldn't search, so this is unresearched.")
        task = background.start("Ferries?", agents=ASK_TO_SEARCH, model=model)
        [ask] = _until(lambda: background.view(task)["waiting"])
        background.answer(task, ask["seq"], False)
        done = _until(lambda: (v := background.view(task))["result"] and v)
        assert search == [] and "unresearched" in done["result"]
        refusal = str(model.calls[-1][-1])
        assert "not approved" in refusal

    def test_on_tools_just_run(self, search):
        model = scripted_model({"tool": "tavily_search", "input": {"query": "ferries"}}, "Hourly.")
        task = background.start("Ferries?", agents={"researcher": {"tools": {"web_read": "off"}}}, model=model)
        done = _until(lambda: (v := background.view(task))["result"] and v)
        assert done["result"] == "Hourly." and search == ["ferries"]
        assert not [e for e in done["events"] if e["type"] == "ask"]

    def test_unknown_task(self):
        with pytest.raises(KeyError):
            background.view("nope")


class TestCoderOneAtATime:
    """The coder's max_concurrent: 1 holds across chats, each on its own event loop."""

    async def test_two_tasks_never_overlap(self, stub, monkeypatch):  # noqa: F811 (the fixture)
        import coding
        active, peak = [0], [0]

        class SlowCoder:
            def __init__(self, **kwargs):
                pass

            async def invoke_async(self, _):
                active[0] += 1
                peak[0] = max(peak[0], active[0])
                await asyncio.sleep(0.3)
                active[0] -= 1
                return "Done."

        monkeypatch.setattr(coding, "Agent", SlowCoder)
        # Two chats, two threads, two loops.
        results = await asyncio.gather(*(asyncio.to_thread(asyncio.run, _run(repo="owner/repo", task=t))
                                         for t in ("first", "second")))
        assert peak[0] == 1
        assert [r["status"] for r in results] == ["ok", "ok"]


class TestChatAsksFirst:
    """A chat's "ask" tool: Woodwork's ask becomes an approve card in the chat
    while the agent waits on its own thread; approving runs the tool."""

    def _chat(self, monkeypatch, answer):
        import runtime
        deleted = []

        @tool(name="delete_todo")
        def delete_todo(id: str) -> str:
            """Delete a to-do.

            Args:
                id: The to-do's id.
            """
            deleted.append(id)
            return "deleted"

        class FakeClient:
            def start(self):
                pass

            def list_tools_sync(self):
                return [delete_todo]

            def stop(self, *a):
                pass

        model = scripted_model({"tool": "delete_todo", "input": {"id": "t1"}}, "Done.")
        monkeypatch.setattr(runtime, "_mcp_client", lambda *a, **k: FakeClient())
        monkeypatch.setattr(runtime, "_model", lambda **kw: model)

        async def go():
            events = []
            async for kind, payload in runtime.stream_reply(
                    [{"role": "user", "content": "Delete t1"}], "Will", run_id="r1",
                    agents={"atlas": {"tools": {"delete_todo": "ask"}, "subagents": []}}):
                events.append((kind, payload))
                if kind == "progress" and payload.get("type") == "question":
                    questions.deliver("r1", payload["questionId"], answer)
            return events

        return asyncio.run(go()), deleted

    def test_approved(self, monkeypatch):
        events, deleted = self._chat(monkeypatch, "Approve")
        [card] = [p for k, p in events if k == "progress" and p.get("type") == "question"]
        assert card["kind"] == "approval" and card["tool"] == "delete_todo" and card["input"] == {"id": "t1"}
        assert deleted == ["t1"]
        [result] = [p for k, p in events if k == "progress" and p.get("type") == "tool_result"]
        assert result["status"] == "success" and result["output"] == "deleted"
        assert "".join(p for k, p in events if k == "token") == "Done."

    def test_rejected(self, monkeypatch):
        events, deleted = self._chat(monkeypatch, "Reject")
        assert deleted == []
        assert "".join(p for k, p in events if k == "token") == "Done."
