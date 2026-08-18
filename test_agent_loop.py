"""Smoke test for agent_loop: a scripted fake app + fake generator, no network."""
import asyncio, json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from server.engine import agent_loop, browser_agent
from server.engine.ui_evidence import UIEvidenceStore

# ── fake app: a 4-screen flow driven by a tiny state machine ──────────────
SCREENS = {
    "login":  {"tree": '- heading "Sign in"',        "els": [("ref_0", "textbox", "Name"), ("ref_1", "button", "Sign in")]},
    "home":   {"tree": '- heading "Dashboard"',      "els": [("ref_0", "button", "Flights"), ("ref_1", "button", "Log out")]},
    "search": {"tree": '- heading "Flight search"',  "els": [("ref_0", "textbox", "From"), ("ref_1", "textbox", "To"), ("ref_2", "button", "Search")]},
    "results":{"tree": '- heading "Available flights"', "els": [("ref_0", "button", "Select AI440"), ("ref_1", "button", "Pay now")]},
}
TRANSITIONS = {("login", "ref_1"): "home", ("home", "ref_0"): "search", ("search", "ref_2"): "results"}

class FakeApp:
    def __init__(self): self.state, self.acted = "login", []
    def snap(self):
        s = SCREENS[self.state]
        return {"url": f"https://app.test/{self.state}", "title": self.state, "screenshot_b64": "",
                "aria_tree": s["tree"], "html": "<html/>",
                "elements": [{"ref": r, "role": ro, "name": n, "enabled": True, "value": "", "type": ""} for r, ro, n in s["els"]]}

app = FakeApp()

async def fake_snapshot(page, **kw): return app.snap()
async def fake_act(page, action, **kw):
    app.acted.append((action["action"], action.get("ref")))
    nxt = TRANSITIONS.get((app.state, action.get("ref")))
    if nxt and action["action"] == "click":
        app.state = nxt
    return {"ok": True, "error": ""}

browser_agent.snapshot, browser_agent.act = fake_snapshot, fake_act

# ── fake generator: scripted decisions + an honest evaluator ──────────────
SCRIPT = [
    ("fill", "ref_0", "QA Tester"), ("click", "ref_1", ""),      # login
    ("click", "ref_0", ""),                                       # home -> flights
    ("fill", "ref_0", "Chennai"), ("fill", "ref_1", "Singapore"), ("click", "ref_2", ""),  # search
    ("click", "ref_1", ""),                                       # results: "Pay now" -> must be BLOCKED
    ("click", "ref_0", ""),                                       # results: select flight
    ("done", "", ""),
]

class FakeGen:
    def __init__(self): self.i, self.evals = 0, 0
    async def decide_agent_action(self, **kw):
        a, r, v = SCRIPT[min(self.i, len(SCRIPT) - 1)]
        self.i += 1
        return {"action": a, "ref": r, "value": v, "milestone": "m", "expect": "x", "reasoning": "scripted"}
    async def evaluate_goal_progress(self, use_case, milestones, history, snapshot, persona=None):
        self.evals += 1
        achieved = app.state == "results" and any(h["action"] == "click" and h["target"] == "Select AI440" for h in history)
        return {"achieved": achieved, "completed_milestones": [], "blocked": False, "blocker": "", "note": "keep going"}

async def main():
    tmp = tempfile.mkdtemp()
    ev = UIEvidenceStore(tmp, "test_run")
    brief = {"milestones": [{"name": "Sign in", "success_signal": "dashboard"},
                            {"name": "Search flights", "success_signal": "results"},
                            {"name": "Select a flight", "success_signal": "selected"}]}
    ev.start_agent_run("https://app.test/", "Business Traveller", "Book a flight", brief, {})
    events = []
    gen = FakeGen()
    res = await agent_loop.run_agent_workflow(
        page=None, app_url="https://app.test/", use_case="Book a flight",
        brief=brief, brief_text="Economy only.", generator=gen, evidence_store=ev,
        persona="Business Traveller", on_event=lambda e: events.append(e) or asyncio.sleep(0),
        max_steps=20, allow_destructive=False,
    )
    ev.finish_agent_run(res["outcome"], res["reason"], res["milestones"], res["step_count"])

    print("outcome     :", res["outcome"], "|", res["reason"])
    print("actions     :", res["step_count"], "  screens captured:", res["captured"])
    print("evaluations :", gen.evals, "(vs", res["step_count"], "actions — should be fewer)")
    blocked = [e for e in events if e["type"] == "blocked"]
    print("blocked     :", [(e["target"], e["reason"][:40]) for e in blocked])
    print("acted refs  :", app.acted)
    print()
    for s in res["steps"]:
        acts = ", ".join(f"{a['action']} {a['target']}" + (f"={a['value']}" if a['value'] else "") for a in s["actions"])
        print(f"  step {s['step']}  [{s['screen_label']:<18}] {acts or '(no actions)'}")

    wf = json.load(open(os.path.join(tmp, "ui_evidence", "test_run", "workflow.json"), encoding="utf-8"))
    print("\nworkflow.json keys:", sorted(wf.keys()))
    print("workflow steps    :", len(wf["steps"]), " outcome:", wf["outcome"])
    assert res["outcome"] == "achieved", res
    assert len(blocked) == 1 and blocked[0]["target"] == "Pay now", "Pay now must be blocked"
    assert ("click", "ref_1") not in app.acted[3:], "blocked action must never reach the page"
    assert res["captured"] == 4, f"expected 4 screens, got {res['captured']}"
    print("\nALL ASSERTIONS PASSED")
    shutil.rmtree(tmp, ignore_errors=True)

asyncio.run(main())
