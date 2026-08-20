"""
Runs Playwright work on an event loop that can actually spawn a subprocess.

The problem this solves, precisely:

    uvicorn/loops/asyncio.py
        if sys.platform == "win32" and not use_subprocess:
            return asyncio.ProactorEventLoop
        return asyncio.SelectorEventLoop

`use_subprocess` is True when uvicorn itself needs child processes — that is,
when `--reload` or `--workers` is in play. So on Windows, running the dev server
with `--reload` hands the application a SelectorEventLoop, and a
SelectorEventLoop cannot create subprocesses at all:

    File "asyncio/base_events.py", line 539, in _make_subprocess_transport
        raise NotImplementedError

Playwright launches the browser as a subprocess, so every walkthrough died there
with a bare NotImplementedError the moment the server was started the ordinary
way. Telling everyone to remember `--no-reload` is not a fix; it trades the core
feature against hot reload and fails silently when someone forgets.

Instead: if the loop we are on cannot spawn subprocesses, run the browser
coroutine on a dedicated ProactorEventLoop in a worker thread, and marshal its
progress events back to the server loop. On Linux/macOS, and on Windows without
`--reload`, nothing is offloaded — the work runs inline exactly as before.
"""
import asyncio
import sys
import threading
from typing import Any, Awaitable, Callable, Optional


def loop_supports_subprocess(loop: Optional[asyncio.AbstractEventLoop] = None) -> bool:
    """Can this event loop start a child process?"""
    if sys.platform != "win32":
        return True
    try:
        loop = loop or asyncio.get_running_loop()
    except RuntimeError:
        return False
    # On Windows only the Proactor loop implements subprocess transports.
    return isinstance(loop, asyncio.ProactorEventLoop)


def _bridge_callback(
    callback: Optional[Callable[[Any], Awaitable[None]]],
    server_loop: asyncio.AbstractEventLoop,
):
    """Let a coroutine on the worker loop await a callback owned by the server loop.

    Progress events feed an SSE stream whose asyncio primitives belong to the
    server loop; touching them from another thread is undefined behaviour.
    run_coroutine_threadsafe schedules the callback on its own loop, and
    wrap_future turns the resulting concurrent future back into something the
    worker loop can await.
    """
    if callback is None:
        return None

    async def bridged(event: Any) -> None:
        future = asyncio.run_coroutine_threadsafe(callback(event), server_loop)
        await asyncio.wrap_future(future)

    return bridged


async def run_browser_task(
    fn: Callable[..., Awaitable[Any]],
    *args: Any,
    on_event: Optional[Callable[[Any], Awaitable[None]]] = None,
    **kwargs: Any,
) -> Any:
    """Await fn(*args, on_event=..., **kwargs) somewhere it can drive a browser.

    Runs inline when the current loop already supports subprocesses. Otherwise
    runs fn on a private ProactorEventLoop in a worker thread, with on_event
    bridged back to the calling loop. Exceptions propagate to the caller either
    way, so error handling upstream is unchanged.
    """
    if loop_supports_subprocess():
        return await fn(*args, on_event=on_event, **kwargs)

    server_loop = asyncio.get_running_loop()
    bridged = _bridge_callback(on_event, server_loop)
    done: asyncio.Future = server_loop.create_future()

    def worker() -> None:
        worker_loop = asyncio.ProactorEventLoop()
        try:
            asyncio.set_event_loop(worker_loop)
            result = worker_loop.run_until_complete(fn(*args, on_event=bridged, **kwargs))
        except BaseException as exc:  # noqa: BLE001 - re-raised on the server loop
            server_loop.call_soon_threadsafe(_set_exception, done, exc)
        else:
            server_loop.call_soon_threadsafe(_set_result, done, result)
        finally:
            try:
                worker_loop.close()
            finally:
                asyncio.set_event_loop(None)

    thread = threading.Thread(
        target=worker, name="playwright-runtime", daemon=True
    )
    thread.start()
    return await done


def _set_result(future: asyncio.Future, value: Any) -> None:
    if not future.done():
        future.set_result(value)


def _set_exception(future: asyncio.Future, exc: BaseException) -> None:
    if not future.done():
        future.set_exception(exc)


def describe() -> str:
    """One line for startup logging."""
    if sys.platform != "win32":
        return "browser runs inline (subprocess-capable loop)"
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return "browser runtime not yet bound to a loop"
    if isinstance(loop, asyncio.ProactorEventLoop):
        return "browser runs inline (ProactorEventLoop)"
    return (
        f"browser runs on a worker ProactorEventLoop "
        f"({type(loop).__name__} cannot spawn subprocesses)"
    )
