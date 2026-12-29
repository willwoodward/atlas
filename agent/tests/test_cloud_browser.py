"""The researchers' server browser: off unless switched on, never with safer web access."""
import cloud_browser
import web_fetch


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("ATLAS_CLOUD_BROWSER", raising=False)
    assert not cloud_browser.enabled() and cloud_browser.tools() == []


def test_on_gives_one_filtered_browser(monkeypatch):
    monkeypatch.setenv("ATLAS_CLOUD_BROWSER", "1")
    web_fetch._safe.set(False)
    [client] = cloud_browser.tools()  # not started: it starts with the agent that uses it
    assert "browser_handoff" not in cloud_browser.TOOLS and "browser_read" in cloud_browser.TOOLS
    assert client is not None


def test_never_with_safer_web_access(monkeypatch):
    monkeypatch.setenv("ATLAS_CLOUD_BROWSER", "1")
    token = web_fetch._safe.set(True)
    try:
        assert cloud_browser.tools() == []
    finally:
        web_fetch._safe.reset(token)
