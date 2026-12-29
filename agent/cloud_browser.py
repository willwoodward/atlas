"""
A browser on the server for researchers: Woodwork's (`woodwork browser mcp`),
in Lightpanda, for public pages that fetch_page / http_request can't read
because they're built in JavaScript.

Not the browser helper. That one runs on the user's laptop, with their
sign-ins, and hands pages over to pay; this one has no sign-ins, can't reach
the API or other containers (private addresses are refused), and never runs
Chromium (too big for the droplet).

Off unless ATLAS_CLOUD_BROWSER=1, and never with safer web access on: a
browser can open any public URL, which is exactly what safer access forbids.
"""
import os

from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from strands.tools.mcp import MCPClient

from web_fetch import safe_mode

# Reading and moving around; typing too, for a site's own search box. Handoff
# and screenshots are left out: there's no person next to this browser, and no
# Chromium.
TOOLS = ["browser_read", "browser_open", "browser_snapshot", "browser_click",
         "browser_type", "browser_select", "browser_press", "browser_scroll", "browser_back"]


def enabled() -> bool:
    return os.getenv("ATLAS_CLOUD_BROWSER") == "1" and not safe_mode()


def tools() -> list:
    """The browser as a tool provider for one agent (one Lightpanda each,
    started on first use, stopped with the agent), or nothing."""
    if not enabled():
        return []
    server = StdioServerParameters(
        command="woodwork",
        args=["browser", "mcp", "--tier", "lightpanda", "--no-record"],
        env={**os.environ, "WOODWORK_HOME": os.getenv("WOODWORK_HOME", "/tmp/woodwork")},
    )
    return [MCPClient(lambda: stdio_client(server), tool_filters={"allowed": TOOLS})]
