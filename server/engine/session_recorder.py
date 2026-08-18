"""
Session recorder — opens a real browser, lets a HUMAN drive, and captures
each distinct screen they visit.

The autonomous navigation agent can't get past the flight search without
inventory that test data may not produce, and every screen after that stays
disabled. Rather than guess, this hands the wheel to the person: they walk
the real workflow themselves and every screen they land on is captured
automatically, so the manual is built from screens that provably exist.

Capture is driven by *stability*, not by clicks: the accessibility tree is
polled, and a screen is captured once it has stopped changing for a moment
and differs from the last thing captured. That avoids photographing
half-rendered pages and avoids duplicating a screen the user is merely
scrolling around in.
"""
import asyncio
import time
from typing import Any, Callable, Dict, List, Optional

from playwright.async_api import Page, async_playwright

from . import browser_agent

# Both live in browser_agent because the autonomous agent loop needs the same
# two answers this recorder does: "is this a different screen?" and "what do
# we call it?".
_fingerprint = browser_agent.fingerprint
_screen_label = browser_agent.screen_label


async def record_session(
    app_url: str,
    evidence_store,
    login: Optional[Dict[str, str]] = None,
    poll_seconds: float = 1.0,
    stable_seconds: float = 1.6,
    max_screens: int = 60,
    on_capture: Optional[Callable[[Dict[str, Any]], Any]] = None,
    max_duration_seconds: int = 3600,
) -> List[Dict[str, Any]]:
    """
    Open a visible browser at `app_url` and capture every distinct screen the
    user visits, until they close the browser (or the limits are hit).

    Returns a list of captured screens:
      [{index, label, url, title, screenshot_path, aria_tree, elements}]
    """
    captured: List[Dict[str, Any]] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context(no_viewport=True)
        page = await context.new_page()

        await page.goto(app_url, wait_until="domcontentloaded", timeout=45000)
        await browser_agent.settle(page)

        if login:
            try:
                await browser_agent.login(
                    page, login.get("name", ""), login.get("email", ""), login.get("office", "")
                )
            except Exception:
                pass  # user can sign in by hand

        started = time.monotonic()
        last_captured_fp: Optional[str] = None
        pending_fp: Optional[str] = None
        pending_since = 0.0

        while True:
            if page.is_closed() or len(captured) >= max_screens:
                break
            if time.monotonic() - started > max_duration_seconds:
                break

            try:
                snap = await browser_agent.snapshot(page, include_html=True)
            except Exception:
                # Navigating/closing mid-snapshot is normal while a human drives.
                if page.is_closed():
                    break
                await asyncio.sleep(poll_seconds)
                continue

            fp = _fingerprint(snap.get("aria_tree", ""))
            now = time.monotonic()

            if fp != pending_fp:
                pending_fp = fp
                pending_since = now
            elif fp != last_captured_fp and (now - pending_since) >= stable_seconds:
                index = len(captured)
                label = _screen_label(snap)
                path = evidence_store.record_step(
                    index=index,
                    title=label,
                    snapshot=snap,
                    actions=[{"action": "manual", "ref": "", "ok": True, "error": ""}],
                    outcome="recorded_by_user",
                    reached=True,
                )
                entry = {
                    "index": index,
                    "label": label,
                    "url": snap.get("url", ""),
                    "title": snap.get("title", ""),
                    "screenshot_path": path,
                    "aria_tree": snap.get("aria_tree", ""),
                    "elements": snap.get("elements", []),
                }
                captured.append(entry)
                last_captured_fp = fp
                if on_capture:
                    try:
                        result = on_capture(entry)
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception:
                        pass

            await asyncio.sleep(poll_seconds)

        try:
            await browser.close()
        except Exception:
            pass

    return captured
