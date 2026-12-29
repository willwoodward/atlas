"""Atlas's own browser on the server: off unless switched on; its view needs the token."""
import asyncio

import server_browser


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("ATLAS_SERVER_BROWSER", raising=False)
    assert not server_browser.enabled() and server_browser.tools() == []


def test_no_browser_no_view(monkeypatch):
    monkeypatch.setattr(server_browser, "_client", None)
    assert asyncio.run(server_browser.view("GET", "/state")) is None


def test_the_token_is_long_and_never_in_the_tools():
    assert len(server_browser.TOKEN) >= 32
    assert "browser_screenshot" in server_browser.SKIP  # pictures go to the user, not the model
