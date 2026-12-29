"""
Out-of-band progress reporting from subagents to the UI.

A researcher or coder can work for minutes while the orchestrator emits nothing,
so subagents report through a queue the runtime drains alongside the model
stream. The queue is held in a contextvar because Strands spawns its own asyncio
tasks for tool execution, and contextvars are copied into those tasks — so a
subagent can find the queue without it being threaded through every call.

Emitting is best effort. Progress is a nicety; losing an event must never take
down the run that produced it.

Agents run on their own thread and event loop (runtime.py), and Woodwork runs
handlers on threads of their own, so emitting is thread-safe: from anywhere but
the queue's loop, the event is handed to that loop.
"""
import asyncio
import contextvars
import logging

log = logging.getLogger("atlas.agent.progress")

_progress: contextvars.ContextVar = contextvars.ContextVar("atlas_progress", default=None)


def set_progress_queue(queue) -> None:
    """Called by the runtime before a run, once the queue exists."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    _progress.set((queue, loop) if queue is not None else None)


def emitter():
    """emit, bound to this run's queue, for code that runs outside its context."""
    target = _progress.get()
    return lambda event: _put(target, event)


def emit(event: dict) -> None:
    _put(_progress.get(), event)


def _put(target, event: dict) -> None:
    if target is None:
        return
    queue, loop = target
    try:
        if loop is not None and not _on(loop):
            loop.call_soon_threadsafe(queue.put_nowait, event)
        else:
            queue.put_nowait(event)
    except Exception:  # full or closed — progress is best effort
        log.debug("Could not emit progress", exc_info=True)


def _on(loop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False
