"""
Agent loop — drives a live application toward a stated GOAL and captures the
run as manual-ready evidence.

The difference from server/engine/workflow_runner.py is what steers. There,
an existing .docx supplied the step list and the agent tried to reach each
heading in turn; a run was impossible without a reference manual, and the
manual could only ever document what it already documented. Here the input is
"persona + use case" and the agent works out the route itself, so a workflow
that has never been written down can still be captured.

    observe → decide → act → verify → capture → evaluate → repeat

Three design choices carry most of the weight:

VERIFY IS CHEAP FIRST. Every action is checked by comparing the screen's
fingerprint (browser_agent.fingerprint) before and after. A click that
silently did nothing is caught for free, without spending a vision call to
discover it. Only the goal evaluation costs a model call, and it runs on
state changes rather than on every step.

CAPTURE IS PER SCREEN, NOT PER ACTION. A step in the finished manual is one
screen plus the actions the user performs on it — filling six fields does not
deserve six near-identical screenshots. The screenshot for a screen keeps
being refreshed while the agent works on it, so what lands in the manual is
the form as filled in, not as first encountered.

THE ACTOR DOES NOT GRADE ITSELF. The agent's own "done" is treated as a
request, not a verdict; generator.evaluate_goal_progress() confirms it
against the actual screen. The older loop let one call both act and declare
success, and server/engine/screen_matcher.py exists to clean up after that
going wrong.

Termination is bounded from several directions at once — goal achieved, step
budget, per-milestone budget, no-progress detector, hard block, wall clock —
because in practice an agent gets stuck far more often than it gets lost.
"""
import re
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from playwright.async_api import Page

from . import browser_agent

OUTCOME_ACHIEVED = "achieved"
OUTCOME_MAX_STEPS = "max_steps_exhausted"
OUTCOME_NO_PROGRESS = "no_progress"
OUTCOME_BLOCKED = "blocked"
OUTCOME_GAVE_UP = "gave_up"
OUTCOME_TIMED_OUT = "timed_out"
OUTCOME_DONE_DISPUTED = "done_disputed"

# Actions that move money or destroy data. A goal-driven agent pointed at a
# booking application WILL eventually reach a Pay button -- that is the whole
# point of the workflow -- so this is a default rather than a prohibition:
# runs opt in with allow_destructive=True once the target is known to be a
# throwaway test environment. Matching is on the element's accessible name,
# which is what the user sees on the button.
_DESTRUCTIVE = re.compile(
    r"\b(pay|paye?ment|purchase|buy\s+now|checkout|place\s+order|"
    r"confirm\s+(and\s+)?(pay|payment|purchase|order)|"
    r"delete|permanently\s+remove|refund|"
    r"cancel\s+(booking|order|reservation|subscription)|"
    r"deactivate|terminate\s+account)\b",
    re.I,
)


def _is_destructive(name: str) -> bool:
    return bool(_DESTRUCTIVE.search(name or ""))


def _same_origin(url: str, app_url: str) -> bool:
    """Whether a goto target stays inside the application under test.

    An agent that follows an outbound link -- a payment provider, an SSO
    portal, a help site -- is both off-mission and outside the boundary the
    user authorised, and its screenshots would document someone else's
    product. Navigation the *application* performs is untouched; this only
    constrains navigation the agent invents.
    """
    try:
        target, base = urlparse(url), urlparse(app_url)
        if not target.netloc:
            return True  # relative path
        return target.netloc.lower() == base.netloc.lower()
    except Exception:
        return False


class _Screen:
    """One screen being worked on, and the actions performed on it.

    Its snapshot is refreshed while the agent stays put, so the screenshot
    finally recorded shows the screen in the state the reader should see it
    in -- a search form with its values entered, not an empty one.
    """

    def __init__(self, snapshot: Dict[str, Any], milestone: str):
        self.snapshot = snapshot
        self.milestone = milestone
        self.actions: List[Dict[str, Any]] = []
        self.label = browser_agent.screen_label(snapshot)


async def run_agent_workflow(
    page: Page,
    app_url: str,
    use_case: str,
    brief: Dict[str, Any],
    brief_text: str,
    generator,
    evidence_store,
    persona: Optional[str] = None,
    test_data: Optional[Dict[str, Any]] = None,
    on_event: Optional[Callable[[Dict[str, Any]], Any]] = None,
    max_steps: int = 60,
    max_steps_per_milestone: int = 12,
    no_progress_limit: int = 4,
    max_seconds: int = 900,
    evaluate_every: int = 3,
    allow_destructive: bool = False,
) -> Dict[str, Any]:
    """
    Walk the application toward `use_case`, capturing evidence as it goes.

    Returns {outcome, steps, milestones, reason, step_count, captured}.
    `steps` is the manual-ready evidence: one entry per screen, each with its
    screenshot path and the actions performed on it.
    """
    async def emit(event: Dict[str, Any]):
        if on_event:
            try:
                await on_event(event)
            except Exception:
                pass

    milestones: List[Dict[str, Any]] = [
        {"name": m["name"], "success_signal": m.get("success_signal", ""), "status": "pending"}
        for m in brief.get("milestones", [])
    ]
    if milestones:
        milestones[0]["status"] = "active"

    def current_milestone_name() -> Optional[str]:
        for m in milestones:
            if m["status"] == "active":
                return m["name"]
        return None

    def advance_milestone() -> Optional[str]:
        """Move the [>] marker to the first still-pending milestone."""
        for m in milestones:
            if m["status"] == "pending":
                m["status"] = "active"
                return m["name"]
        return None

    started = time.monotonic()
    history: List[Dict[str, Any]] = []
    captured: List[Dict[str, Any]] = []
    step_count = 0
    no_progress = 0
    steps_on_milestone = 0
    disputed_done = 0
    evaluator_note = ""
    outcome = OUTCOME_MAX_STEPS
    reason = "ran out of steps"

    snapshot = await browser_agent.snapshot(page)
    last_fp = browser_agent.fingerprint(snapshot.get("aria_tree", ""))
    screen = _Screen(snapshot, current_milestone_name() or "")

    def finalize_screen(scr: _Screen, verified: bool = True) -> Dict[str, Any]:
        """Persist one screen and the actions taken on it as a manual step."""
        index = len(captured)
        path = evidence_store.record_agent_step(
            index=index,
            milestone=scr.milestone,
            screen_label=scr.label,
            snapshot=scr.snapshot,
            actions=scr.actions,
            verified=verified,
        )
        entry = {
            "step": index,
            "milestone": scr.milestone,
            "screen_label": scr.label,
            "url": scr.snapshot.get("url", ""),
            "screenshot_path": path,
            "actions": scr.actions,
            "verified": verified,
        }
        captured.append(entry)
        return entry

    async def capture_and_emit(scr: _Screen):
        entry = finalize_screen(scr)
        await emit({
            "type": "agent_step",
            "index": entry["step"],
            "milestone": entry["milestone"],
            "title": entry["screen_label"],
            "url": entry["url"],
            "action_count": len(entry["actions"]),
            "screenshot_b64": scr.snapshot.get("screenshot_b64", ""),
        })
        # Shape the existing manual-run UI already understands.
        await emit({
            "type": "step_done",
            "index": entry["step"],
            "total": max(len(milestones), entry["step"] + 1),
            "title": entry["screen_label"],
            "outcome": entry["milestone"] or "captured",
            "reached": True,
            "action_count": len(entry["actions"]),
            "url": entry["url"],
            "screenshot_b64": scr.snapshot.get("screenshot_b64", ""),
        })

    await emit({
        "type": "log",
        "message": f"Working toward: {use_case}"
                   + (f" — plan: {' → '.join(m['name'] for m in milestones)}" if milestones else ""),
    })

    while True:
        if step_count >= max_steps:
            outcome, reason = OUTCOME_MAX_STEPS, f"step budget of {max_steps} exhausted"
            break
        if time.monotonic() - started > max_seconds:
            outcome, reason = OUTCOME_TIMED_OUT, f"exceeded {max_seconds}s"
            break

        # A milestone that eats the whole budget starves the rest of the run.
        # Abandoning it keeps the remaining milestones reachable, and the
        # abandonment is recorded rather than silently swallowed.
        if milestones and steps_on_milestone >= max_steps_per_milestone:
            for m in milestones:
                if m["status"] == "active":
                    m["status"] = "abandoned"
                    await emit({"type": "milestone", "name": m["name"], "status": "abandoned"})
            steps_on_milestone = 0
            nxt = advance_milestone()
            if nxt:
                await emit({"type": "milestone", "name": nxt, "status": "active"})
                evaluator_note = (
                    f"The previous milestone was abandoned after {max_steps_per_milestone} actions. "
                    f"Move on to '{nxt}'."
                )
            else:
                outcome, reason = OUTCOME_NO_PROGRESS, "every milestone exhausted its budget"
                break

        ref_names = {e["ref"]: e.get("name", "") for e in snapshot.get("elements", [])}
        ref_types = {e["ref"]: (e.get("type") or "").lower() for e in snapshot.get("elements", [])}

        decision = await generator.decide_agent_action(
            use_case=use_case,
            brief_text=brief_text,
            milestones=milestones,
            current_milestone=current_milestone_name(),
            snapshot=snapshot,
            history=history,
            persona=persona,
            test_data=test_data,
            steps_remaining=max_steps - step_count,
            evaluator_note=evaluator_note,
        )
        evaluator_note = ""

        kind = (decision.get("action") or "").lower()
        ref = decision.get("ref") or ""
        target_name = ref_names.get(ref, "")
        # Never let a typed secret reach the evidence file or the prompt trail.
        value = "" if ref_types.get(ref) == "password" else (decision.get("value") or "")

        if kind == "give_up":
            outcome = OUTCOME_GAVE_UP
            reason = decision.get("reasoning", "agent gave up")
            break

        if kind == "done":
            step_count += 1
            verdict = await generator.evaluate_goal_progress(
                use_case, milestones, history, snapshot, persona
            )
            await emit({
                "type": "verdict",
                "achieved": verdict["achieved"],
                "note": verdict["note"],
                "requested_by": "agent",
            })
            for i in verdict["completed_milestones"]:
                if milestones[i]["status"] != "done":
                    milestones[i]["status"] = "done"
                    await emit({"type": "milestone", "name": milestones[i]["name"], "status": "done"})
            if verdict["achieved"]:
                outcome, reason = OUTCOME_ACHIEVED, verdict["note"] or "task complete"
                break
            disputed_done += 1
            if disputed_done >= 3:
                outcome = OUTCOME_DONE_DISPUTED
                reason = "agent declared the task complete three times; the evaluator disagreed each time"
                break
            evaluator_note = verdict["note"] or "The task is not complete yet — keep going."
            continue

        # --- safety gate -------------------------------------------------
        blocked_reason = ""
        if kind == "goto" and not _same_origin(value, app_url):
            blocked_reason = f"navigating to {value} would leave the application under test"
        elif not allow_destructive and kind in ("click", "press", "check") and _is_destructive(target_name):
            blocked_reason = (
                f'"{target_name}" looks irreversible (payment or deletion). Re-run with '
                f"allow_destructive enabled if this is a disposable test environment."
            )

        if blocked_reason:
            step_count += 1
            steps_on_milestone += 1
            history.append({
                "step": step_count, "action": kind, "target": target_name, "value": value,
                "ok": False, "blocked": True, "error": blocked_reason,
            })
            await emit({"type": "blocked", "action": kind, "target": target_name, "reason": blocked_reason})
            evaluator_note = (
                f"{blocked_reason} Do not attempt it again — if the task cannot be finished "
                f"without it, say give_up."
            )
            continue
        # -----------------------------------------------------------------

        result = await browser_agent.act(page, decision)
        step_count += 1
        steps_on_milestone += 1

        action_record = {
            "step": step_count,
            "action": kind,
            "target": target_name,
            "ref": ref,
            "value": value,
            "ok": result["ok"],
            "error": result["error"],
            "expect": decision.get("expect", ""),
            "reasoning": decision.get("reasoning", ""),
        }
        history.append(action_record)
        screen.actions.append(action_record)

        await emit({
            "type": "action",
            "step": step_count,
            "action": kind,
            "target": target_name,
            "value": value,
            "ok": result["ok"],
            "error": result["error"],
            "reasoning": decision.get("reasoning", ""),
        })

        # --- verify: did the screen actually move? -----------------------
        new_snapshot = await browser_agent.snapshot(page)
        new_fp = browser_agent.fingerprint(new_snapshot.get("aria_tree", ""))
        changed = new_fp != last_fp

        if changed:
            await capture_and_emit(screen)
            screen = _Screen(new_snapshot, current_milestone_name() or "")
            last_fp = new_fp
            no_progress = 0
        else:
            # Refresh the working screenshot so the captured image shows the
            # values just entered rather than a blank form.
            screen.snapshot = new_snapshot
            if not result["ok"]:
                no_progress += 1
            elif kind in ("click", "press", "select", "goto"):
                # Succeeded by Playwright's account, yet nothing moved: the
                # action landed on something inert.
                no_progress += 1
                action_record["error"] = action_record["error"] or "no visible effect on the page"
            else:
                no_progress = 0  # a fill legitimately leaves the tree unchanged

        snapshot = new_snapshot

        if no_progress >= no_progress_limit:
            outcome = OUTCOME_NO_PROGRESS
            reason = f"{no_progress} consecutive actions with no visible effect"
            break

        # --- evaluate ----------------------------------------------------
        if changed or step_count % evaluate_every == 0:
            verdict = await generator.evaluate_goal_progress(
                use_case, milestones, history, snapshot, persona
            )
            for i in verdict["completed_milestones"]:
                if milestones[i]["status"] != "done":
                    milestones[i]["status"] = "done"
                    await emit({"type": "milestone", "name": milestones[i]["name"], "status": "done"})
                    if milestones[i]["name"] == current_milestone_name():
                        steps_on_milestone = 0

            if not current_milestone_name():
                nxt = advance_milestone()
                if nxt:
                    steps_on_milestone = 0
                    await emit({"type": "milestone", "name": nxt, "status": "active"})

            if verdict["achieved"]:
                outcome, reason = OUTCOME_ACHIEVED, verdict["note"] or "task complete"
                break
            if verdict["blocked"]:
                outcome = OUTCOME_BLOCKED
                reason = verdict["blocker"] or verdict["note"] or "hard block"
                break
            evaluator_note = verdict["note"]

    # The screen in progress is still worth keeping: on success it IS the
    # confirmation screen, and on failure it shows exactly where the run died.
    await capture_and_emit(screen)

    await emit({
        "type": "log",
        "message": f"Run finished: {outcome} — {reason}. Captured {len(captured)} screens in {step_count} actions.",
    })

    return {
        "outcome": outcome,
        "reason": reason,
        "steps": captured,
        "milestones": milestones,
        "step_count": step_count,
        "captured": len(captured),
    }
