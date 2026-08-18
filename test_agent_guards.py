"""Termination guards: no-progress, disputed done, max_steps, give_up, milestone budget."""
import asyncio, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from server.engine import agent_loop, browser_agent
from server.engine.ui_evidence import UIEvidenceStore

STATIC = {"url": "https://app.test/x", "title": "x", "screenshot_b64": "", "aria_tree": '- heading "Stuck"',
          "html": "", "elements": [{"ref": "ref_0", "role": "button", "name": "Inert", "enabled": True, "value": "", "type": ""}]}

async def snap_static(page, **kw): return dict(STATIC)
async def act_ok(page, action, **kw): return {"ok": True, "error": ""}       # succeeds, changes nothing
browser_agent.snapshot, browser_agent.act = snap_static, act_ok

class Gen:
    """Emits `action` forever; evaluator answers per `verdict`."""
    def __init__(self, action, verdict): self.action, self.verdict, self.evals = action, verdict, 0
    async def decide_agent_action(self, **kw):
        return {**self.action, "milestone": "m", "expect": "e", "reasoning": "r"}
    async def evaluate_goal_progress(self, *a, **k):
        self.evals += 1
        return {"achieved": False, "completed_milestones": [], "blocked": False, "blocker": "", **self.verdict}

async def run(gen, **kw):
    tmp = tempfile.mkdtemp()
    ev = UIEvidenceStore(tmp, "r")
    brief = {"milestones": [{"name": "A", "success_signal": "s"}, {"name": "B", "success_signal": "s"}]}
    ev.start_agent_run("https://app.test/", None, "task", brief, {})
    res = await agent_loop.run_agent_workflow(
        page=None, app_url="https://app.test/", use_case="task", brief=brief, brief_text="",
        generator=gen, evidence_store=ev, max_steps=kw.pop("max_steps", 40), **kw)
    shutil.rmtree(tmp, ignore_errors=True)
    return res

async def main():
    click = {"action": "click", "ref": "ref_0", "value": ""}

    r = await run(Gen(click, {"note": "n"}))
    print(f"inert clicks       -> {r['outcome']:<20} after {r['step_count']} actions")
    assert r["outcome"] == "no_progress" and r["step_count"] == 4

    r = await run(Gen({"action": "done", "ref": "", "value": ""}, {"note": "not yet"}))
    print(f"premature 'done'   -> {r['outcome']:<20} after {r['step_count']} actions")
    assert r["outcome"] == "done_disputed" and r["step_count"] == 3

    r = await run(Gen({"action": "give_up", "ref": "", "value": ""}, {"note": ""}))
    print(f"agent gives up     -> {r['outcome']:<20} after {r['step_count']} actions")
    assert r["outcome"] == "gave_up"

    r = await run(Gen(click, {"blocked": True, "blocker": "CAPTCHA"}))
    print(f"evaluator blocked  -> {r['outcome']:<20} ({r['reason']})")
    assert r["outcome"] in ("blocked", "no_progress")

    # A fill never changes the tree, so only the milestone budget can stop it.
    fill = {"action": "fill", "ref": "ref_0", "value": "v"}
    r = await run(Gen(fill, {"note": "n"}), max_steps=9, max_steps_per_milestone=3)
    print(f"budget exhaustion  -> {r['outcome']:<20} after {r['step_count']} actions, "
          f"milestones={[(m['name'], m['status']) for m in r['milestones']]}")
    assert r["outcome"] in ("max_steps_exhausted", "no_progress")
    assert any(m["status"] == "abandoned" for m in r["milestones"]), "budget must abandon a milestone"

    r = await run(Gen(fill, {"note": "n"}), max_steps=5)
    print(f"step budget        -> {r['outcome']:<20} after {r['step_count']} actions")
    assert r["outcome"] == "max_steps_exhausted" and r["step_count"] == 5

    print("\nALL GUARDS PASSED")

asyncio.run(main())
