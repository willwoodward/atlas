"""
What the UI shows of a tool call: its key argument, or all of them.

Calls are reported as they finish by the `trace` handler (ww.py), which each
run gives a `build` function for its payload shape: the chat's tool_result, a
researcher's research_activity, the coder's coding_activity.
"""
import json
from typing import Any

# Big enough for the cards some tools return for the chat to draw (a category
# breakdown, a day's events), which are parsed from this text.
MAX_DETAIL_CHARS = 8000


def summarise_args(args: Any) -> str:
    """The human-meaningful part of a tool call — its query, URL or command."""
    if not isinstance(args, dict):
        return ""

    # The sandbox tools both take `command`, but it means different things: for
    # the file editor it is the operation ("view", "str_replace") and the path
    # carries the meaning, so show both. For bash it is the shell command
    # itself, which is the single most useful thing to show.
    command, path = args.get("command"), args.get("path")
    if isinstance(command, str) and isinstance(path, str) and command and path:
        return f"{command} {path}"[:160]

    for key in ("query", "url", "urls", "path", "command", "text", "title"):
        value = args.get(key)
        if isinstance(value, list):
            value = value[0] if value else None
        if isinstance(value, str) and value:
            # Commands are often multi-line; the UI renders one line per call.
            return " ".join(value.split())[:160]
    return ""


def pretty_args(args: Any) -> str:
    try:
        return json.dumps(args, indent=2)[:MAX_DETAIL_CHARS]
    except (TypeError, ValueError):
        return str(args)[:MAX_DETAIL_CHARS]
