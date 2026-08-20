"""
Deterministic execution of a flow_spec against the live application.

No LLM calls at all. A run costs whatever the application costs to respond to,
instead of the 60-80 vision calls the goal-driven agent spends rediscovering a
route that never changes.

Output is deliberately the same shape the agent loop produces
(`workflow.json` + numbered PNGs under data/ui_evidence/<run_id>/), so the
document assemblers consume a scripted run and an agent run identically.

When a step fails it records *why*, plus the testids visible at that moment,
and carries on if the step is not critical. That diagnostic matters: completing
or repairing a flow spec should be reading one report, not re-deriving the
route by hand.
"""
import asyncio
import hashlib
import os
import re
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

VISIBLE_TESTIDS_JS = """() => Array.from(document.querySelectorAll('[data-testid]'))
  .filter(e => e.offsetParent !== null)
  .slice(0, 60)
  .map(e => e.getAttribute('data-testid') + (e.disabled ? ' [disabled]' : ''))"""

# The login form is the one screen without data-testid attributes; it is a
# plain accessible form, so it is addressed by role. flow_spec refers to these
# with the __login_* sentinels.
_LOGIN_TARGETS = {
    "__login_name": ("textbox", "Name"),
    "__login_email": ("textbox", "Email"),
    "__login_office": ("textbox", "Office"),
    "__login_submit": ("button", "Sign in with Simple Auth"),
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (value or "").lower()).strip("_") or "screen"


def _digest(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


def resolve(page, target: Dict[str, Any]):
    """Turn a flow_spec target into a Playwright locator."""
    if "testid" in target:
        name = target["testid"]
        if name in _LOGIN_TARGETS:
            role, label = _LOGIN_TARGETS[name]
            return page.get_by_role(role, name=label)
        locator = page.locator(f'[data-testid="{name}"]')
    elif "placeholder" in target:
        locator = page.get_by_placeholder(target["placeholder"])
    elif "text" in target:
        # exact=False so "Continue" still matches a button with padding/icons
        locator = page.get_by_text(target["text"], exact=False)
    elif "role" in target:
        locator = page.get_by_role(target["role"], name=target.get("name", ""))
    else:
        raise ValueError(f"Un-addressable target: {target!r}")

    nth = target.get("nth")
    return locator.nth(nth) if nth is not None else locator.first


def substitute(value: str, params: Dict[str, str]) -> str:
    """Fill {placeholders} in an action value from the run parameters."""
    if not isinstance(value, str):
        return value
    out = value
    for key, val in params.items():
        out = out.replace("{" + key + "}", str(val))
    return out


async def _perform(page, action: Dict[str, Any], params: Dict[str, str], timeout: int) -> Dict[str, Any]:
    """Run one action. Returns a record of what happened."""
    kind = action["action"]
    record = {"action": kind, "label": action.get("label", ""), "ok": True, "error": ""}

    try:
        if kind == "wait":
            await page.wait_for_timeout(action["ms"])
        elif kind == "press":
            await page.keyboard.press(action["key"])
        elif kind == "fill":
            value = substitute(action["value"], params)
            record["value"] = value
            await resolve(page, action["target"]).fill(value, timeout=timeout)
        elif kind == "click":
            locator = resolve(page, action["target"])
            try:
                await locator.click(timeout=timeout)
            except Exception:
                # Several controls are styled wrappers whose real input is
                # visually hidden; a forced click still dispatches correctly.
                await locator.click(timeout=timeout, force=True)
        elif kind == "login":
            # Delegated rather than expressed as fills and a click: the sign-in
            # button stays disabled until the Role dropdown is set as well, and
            # browser_agent.login already encodes that plus the right
            # post-login wait condition.
            from . import browser_agent
            result = await browser_agent.login(
                page,
                substitute("{login_name}", params),
                substitute("{login_email}", params),
                substitute("{login_office}", params),
            )
            if not result["ok"]:
                raise RuntimeError(result["error"])
        else:
            raise ValueError(f"Unknown action {kind!r}")
    except Exception as e:
        record["ok"] = False
        record["error"] = str(e).strip().splitlines()[0][:160]
        if action.get("optional"):
            record["optional"] = True

    return record


async def run_flow(
    page,
    flow: Dict[str, Any],
    params: Dict[str, str],
    evidence_dir: str,
    *,
    on_event: Optional[Callable] = None,
    action_timeout: int = 15000,
    expect_timeout: int = 20000,
    stop_on_critical_failure: bool = True,
) -> Dict[str, Any]:
    """Execute every step of `flow`, capturing a screenshot per documented screen."""
    os.makedirs(evidence_dir, exist_ok=True)
    started = time.time()
    steps: List[Dict[str, Any]] = []
    seen_digests: Dict[str, str] = {}
    captured = 0
    outcome = "completed"
    reason = ""

    async def emit(event):
        if on_event:
            await on_event(event)

    total = len(flow["steps"])
    for index, spec in enumerate(flow["steps"]):
        await emit({
            "type": "step_start", "index": index, "total": total,
            "title": spec["screen"], "milestone": spec["milestone"],
        })

        action_records = []
        for action in spec["actions"]:
            action_records.append(await _perform(page, action, params, action_timeout))

        await page.wait_for_timeout(spec["settle_ms"])

        # Did the screen actually arrive? A step that silently did nothing is
        # worse than one that failed loudly — it produces a confident,
        # duplicate screenshot of the previous screen.
        verified, verify_note = True, ""
        if spec["expect_testid"]:
            try:
                # Wait for it rather than sampling once. A fixed settle is a
                # guess about how long a search takes, and sampling at the end
                # of that guess reported a perfectly good offers screen as
                # missing while the very next step clicked a flight on it.
                await page.locator(f'[data-testid="{spec["expect_testid"]}"]').first.wait_for(
                    state="visible", timeout=expect_timeout
                )
            except Exception:
                verified = False
                verify_note = (f'expected element "{spec["expect_testid"]}" did not appear '
                               f'within {expect_timeout // 1000}s')
        elif spec["expect_text"]:
            body = await page.inner_text("body")
            verified = spec["expect_text"] in body
            if not verified:
                verify_note = f'expected text "{spec["expect_text"]}" not found'

        hard_failures = [r for r in action_records if not r["ok"] and not r.get("optional")]

        screenshot = ""
        duplicate_of = ""
        if spec["capture"]:
            filename = f"step_{index:03d}_{_slug(spec['id'])}.png"
            path = os.path.join(evidence_dir, filename)
            try:
                await page.screenshot(path=path)
                screenshot = filename
                captured += 1
                # A step whose click quietly did nothing still screenshots
                # happily — and an identical image filed under a different
                # heading is worse than a missing one, because the document
                # then states with confidence that two screens look the same.
                digest = _digest(path)
                previous = seen_digests.get(digest)
                if previous is not None:
                    duplicate_of = previous
                    verified = False
                    verify_note = (verify_note + f" screen identical to '{previous}' — "
                                                 f"the step did not change anything").strip()
                else:
                    seen_digests[digest] = spec["id"]
            except Exception as e:
                verify_note = (verify_note + f" screenshot failed: {e}").strip()

        try:
            visible = await page.evaluate(VISIBLE_TESTIDS_JS)
        except Exception:
            visible = []

        record = {
            "step": index,
            "id": spec["id"],
            "screen_label": spec["screen"],
            "milestone": spec["milestone"],
            "manual_section": spec["manual_section"],
            "feature_id": spec["feature_id"],
            "caption": spec["caption"],
            "url": page.url,
            "screenshot": screenshot,
            "verified": verified and not hard_failures,
            "note": verify_note,
            "duplicate_of": duplicate_of,
            "actions": action_records,
        }
        # Only worth the bytes when something needs diagnosing.
        if not record["verified"]:
            record["visible_testids"] = visible
        steps.append(record)

        await emit({
            "type": "step_done", "index": index, "total": total,
            "title": spec["screen"], "reached": record["verified"],
            "screenshot": screenshot,
            "outcome": "ok" if record["verified"] else (verify_note or "action failed"),
            "action_count": len(action_records),
        })

        if hard_failures and spec["critical"] and stop_on_critical_failure:
            outcome = "failed"
            reason = f'step "{spec["id"]}" failed: {hard_failures[0]["error"]}'
            await emit({"type": "log", "message": reason})
            break
        if not verified and spec["critical"] and stop_on_critical_failure:
            outcome = "failed"
            reason = f'step "{spec["id"]}" did not reach its screen: {verify_note}'
            await emit({"type": "log", "message": reason})
            break

    milestones = []
    for record in steps:
        name = record["milestone"]
        existing = next((m for m in milestones if m["name"] == name), None)
        if existing is None:
            milestones.append({
                "name": name,
                "completed": record["verified"],
                "step_range": [record["step"], record["step"]],
            })
        else:
            existing["completed"] = existing["completed"] or record["verified"]
            existing["step_range"][1] = record["step"]

    reached = sum(1 for s in steps if s["verified"])
    if outcome == "completed" and reached < len(steps):
        outcome = "partial"
        reason = f"{len(steps) - reached} of {len(steps)} steps did not reach their screen"

    return {
        "mode": "scripted",
        "flow_id": flow["id"],
        "flow_name": flow["name"],
        "outcome": outcome,
        "reason": reason,
        "captured": captured,
        "reached": reached,
        "step_count": len(steps),
        "duration_seconds": round(time.time() - started, 1),
        "started_at": datetime.utcfromtimestamp(started).isoformat(),
        "finished_at": datetime.utcnow().isoformat(),
        "milestones": milestones,
        "steps": steps,
        "params": params,
    }
