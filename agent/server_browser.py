"""
Atlas's own browser, on the server: Woodwork's (`woodwork browser mcp`), in
place of the browser helper on the laptop, so everything works from the phone.

One browser for the whole agent process, kept between messages: a booking
spans turns (Atlas fills it in, hands it over, you pay, you say "done").
Lightpanda first (light), Chromium for pages that need it and for handing over.
It records the page as it goes (rrweb), and the chat replays that live: no
pictures needed, so Lightpanda can be watched too.

Watching and taking over go through Woodwork's view server, on this
container's loopback only and behind a token the model never sees; main.py
serves them to the API (with your login) as /browser/state, /frame and /take.

Off unless ATLAS_SERVER_BROWSER=1. Then the helper's browser_* tools are left
out (the names are the same) and saved browser workflows don't run.
"""
import os
import secrets
import shutil
import threading
from pathlib import Path

import httpx
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from strands.tools.mcp import MCPClient

VIEW = "127.0.0.1:8791"
HOME = os.getenv("WOODWORK_HOME", "/opt/woodwork")  # the image installs the browser and recorder here
TOKEN = secrets.token_hex(24)  # per process: only this process and its browser know it
SKIP = {"browser_screenshot"}  # pictures cost tokens; you watch it in the chat instead

_lock = threading.Lock()
_client: MCPClient | None = None


def enabled() -> bool:
    return os.getenv("ATLAS_SERVER_BROWSER") == "1"


def tools() -> list:
    """The browser's tools, from the one browser this process keeps (started on first use)."""
    global _client
    if not enabled():
        return []
    with _lock:
        if _client is None or not _client._is_session_active():
            server = StdioServerParameters(
                command="woodwork",
                # Closed after 10 minutes unused (the server's memory is small); Atlas's next
                # browser_open starts it again.
                args=["browser", "mcp", "--view", VIEW, "--idle", "600"],
                env={**os.environ, "WOODWORK_HOME": HOME, "WOODWORK_BROWSER_VIEW_TOKEN": TOKEN},
            )
            # One recording per browser: the last browser's goes (they can be megabytes).
            shutil.rmtree(Path(HOME) / "browser" / "recordings", ignore_errors=True)
            _client = MCPClient(lambda: stdio_client(server), startup_timeout=60)
            _client.start()
        return [t for t in _client.list_tools_sync() if t.tool_name not in SKIP]


async def view(method: str, path: str, body: dict | None = None) -> httpx.Response | None:
    """Ask the view server (state, frame, take); None when no browser is running."""
    if _client is None:
        return None
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            return await client.request(method, f"http://{VIEW}{path}", json=body,
                                        headers={"Authorization": f"Bearer {TOKEN}"})
    except httpx.HTTPError:
        return None
