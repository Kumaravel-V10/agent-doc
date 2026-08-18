"""
Workflow runner — walks a live application through a documented workflow in
ONE forward pass, capturing evidence at each step.

The previous approach reset to the home screen and tried to reach each
manual section independently. That cannot work for a sequential application:
in the target booking app the "Passenger details", "Seats and Services" and
"Order Confirmation" tabs are rendered `[disabled]` until a flight search
actually returns results, so those steps were unreachable from a cold start
by construction -- which is exactly why 24 of 25 sections failed.

Here the run moves forward through the workflow and *keeps* the state it
built up: search results stay loaded, the cart stays filled, so later steps
are reachable because the earlier steps genuinely happened. The reference
document supplies the step order (it already lists the workflow in document
order), and known-good test data is injected so the search returns real
inventory.
"""
from typing import Any, Callable, Dict, List, Optional

from playwright.async_api import Page

from . import browser_agent

# Terminal outcomes for a single step.
OUTCOME_DONE = "done"
OUTCOME_GAVE_UP = "give_up"
OUTCOME_EXHAUSTED = "max_actions_exhausted"
OUTCOME_STUCK = "stuck_repeated_failures"


def _section_description(section: Dict[str, Any], limit: int = 700) -> str:
    parts = []
    for block in section.get("blocks", []):
        if block.get("type") == "paragraph":
            parts.append(block["text"])
        elif block.get("type") == "subheading":
            parts.append(f"[{block['text']}]")
        if sum(len(p) for p in parts) > limit:
            break
    return "\n".join(parts)[:limit]


async def run_step(
    page: Page,
    section: Dict[str, Any],
    generator,
    persona: Optional[str],
    test_data: Optional[Dict[str, Any]],
    completed_steps: List[str],
    max_actions: int = 8,
    next_step_goal: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Drive the browser until the current screen matches `section`, or until
    we run out of attempts. Returns {snapshot, actions, outcome, reached}.

    The action budget is more generous than the old implementation's 4
    because a step here may legitimately need several fills (origin,
    destination, DD/MMM/YYYY) before its goal screen exists at all.
    """
    goal = section.get("heading", "")
    description = _section_description(section)
    actions: List[Dict[str, Any]] = []
    outcome = OUTCOME_EXHAUSTED
    snapshot = await browser_agent.snapshot(page)

    for _ in range(max_actions):
        # Two consecutive failures means the model isn't recovering from the
        # error text it's being shown; stop burning calls on this step.
        if len(actions) >= 2 and not actions[-1]["ok"] and not actions[-2]["ok"]:
            outcome = OUTCOME_STUCK
            break

        decision = await generator.decide_navigation_action(
            step_goal=goal,
            step_description=description,
            snapshot=snapshot,
            actions_so_far=actions,
            persona=persona,
            test_data=test_data,
            completed_steps=completed_steps,
            next_step_goal=next_step_goal,
        )

        kind = (decision.get("action") or "").lower()
        if kind == "done":
            outcome = OUTCOME_DONE
            break
        if kind == "give_up":
            outcome = OUTCOME_GAVE_UP
            break

        result = await browser_agent.act(page, decision)
        actions.append({
            "action": kind,
            "ref": decision.get("ref", ""),
            "value": decision.get("value", ""),
            "reasoning": decision.get("reasoning", ""),
            "ok": result["ok"],
            "error": result["error"],
        })

        # Re-read the page after every action: refs are re-stamped, so the
        # next decision addresses the DOM as it is now, not as it was.
        snapshot = await browser_agent.snapshot(page)

    return {
        "snapshot": snapshot,
        "actions": actions,
        "outcome": outcome,
        "reached": outcome == OUTCOME_DONE,
    }


async def run_workflow(
    page: Page,
    app_url: str,
    sections: List[Dict[str, Any]],
    generator,
    persona: Optional[str],
    test_data: Optional[Dict[str, Any]],
    evidence_store,
    on_event: Optional[Callable[[Dict[str, Any]], Any]] = None,
    max_actions_per_step: int = 8,
    is_ui_section: Optional[List[bool]] = None,
) -> List[Dict[str, Any]]:
    """
    Walk `sections` in document order as a single continuous session.

    `is_ui_section` (from generator.classify_ui_sections) marks which
    sections actually have a screen behind them. Prose-only sections --
    front matter, glossaries, appendices -- are skipped without navigating:
    they have nothing to photograph, and letting the agent hunt for a screen
    that doesn't exist both wastes its whole action budget and drifts the
    browser somewhere unexpected for the steps that follow.

    Only resets to the app's home screen after two consecutive UI steps fail
    outright -- at that point the browser is probably somewhere unexpected
    and a clean start is cheaper than continuing. Otherwise state is
    deliberately carried forward from step to step.
    """
    async def emit(event: Dict[str, Any]):
        if on_event:
            try:
                await on_event(event)
            except Exception:
                pass

    results: List[Dict[str, Any]] = []
    completed_steps: List[str] = []
    consecutive_failures = 0
    total = len(sections)

    for i, section in enumerate(sections):
        title = section.get("heading", f"Step {i + 1}")
        await emit({"type": "step_start", "index": i, "total": total, "title": title})

        if is_ui_section is not None and i < len(is_ui_section) and not is_ui_section[i]:
            results.append({
                "section": section,
                "screenshot_path": None,
                "outcome": "prose_section_no_screen",
                "reached": False,
                "actions": [],
            })
            await emit({
                "type": "step_done",
                "index": i,
                "total": total,
                "title": title,
                "outcome": "documentation section (no screen to capture)",
                "reached": False,
                "action_count": 0,
                "url": "",
                "screenshot_b64": "",
            })
            continue

        if consecutive_failures >= 2:
            await emit({"type": "log", "message": "Lost the thread — returning to the home screen."})
            try:
                await page.goto(app_url, wait_until="domcontentloaded", timeout=20000)
                await browser_agent.settle(page)
            except Exception:
                pass
            consecutive_failures = 0

        try:
            # The next UI-backed step, so the agent knows what state to leave
            # the app in (e.g. actually submit a search whose results the
            # following step is supposed to display).
            next_goal = None
            for j in range(i + 1, len(sections)):
                if is_ui_section is None or j >= len(is_ui_section) or is_ui_section[j]:
                    next_goal = sections[j].get("heading", "")
                    break

            step_result = await run_step(
                page, section, generator, persona, test_data, completed_steps,
                max_actions=max_actions_per_step,
                next_step_goal=next_goal,
            )
        except Exception as e:
            step_result = {
                "snapshot": {"url": page.url, "title": "", "screenshot_b64": "", "aria_tree": "", "elements": [], "html": ""},
                "actions": [],
                "outcome": f"error: {str(e).strip().splitlines()[0][:120]}",
                "reached": False,
            }

        screenshot_path = evidence_store.record_step(
            index=i,
            title=title,
            snapshot=step_result["snapshot"],
            actions=step_result["actions"],
            outcome=step_result["outcome"],
            reached=step_result["reached"],
        )

        if step_result["reached"]:
            completed_steps.append(title)
            consecutive_failures = 0
        else:
            consecutive_failures += 1

        results.append({
            "section": section,
            "screenshot_path": screenshot_path if step_result["reached"] else None,
            "outcome": step_result["outcome"],
            "reached": step_result["reached"],
            "actions": step_result["actions"],
        })

        await emit({
            "type": "step_done",
            "index": i,
            "total": total,
            "title": title,
            "outcome": step_result["outcome"],
            "reached": step_result["reached"],
            "action_count": len(step_result["actions"]),
            "url": step_result["snapshot"].get("url", ""),
            "screenshot_b64": step_result["snapshot"].get("screenshot_b64", "") if step_result["reached"] else "",
        })

    return results
