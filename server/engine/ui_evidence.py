"""
UI Evidence Store — persists what the browser agent actually saw during a
walkthrough run, so the captured evidence is auditable after the fact and
reusable without re-crawling the live application.

This is the "what the application does" half of the documentation pipeline
(the vector store supplies the "why/when" half, see context_builder.py).
Keeping it on disk rather than only in memory means a failed or partial run
can still be inspected, and a generated manual can be traced back to the
exact screen it was written from.
"""
import base64
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

_UNSAFE = re.compile(r"[^a-zA-Z0-9_-]+")


def _safe(text: str, limit: int = 40) -> str:
    return _UNSAFE.sub("_", text or "")[:limit].strip("_") or "step"


class UIEvidenceStore:
    """One instance per run. Writes into data/ui_evidence/<run_id>/."""

    def __init__(self, base_dir: str, run_id: str):
        self.run_id = run_id
        self.dir = os.path.join(base_dir, "ui_evidence", run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.steps: List[Dict[str, Any]] = []
        self.meta: Dict[str, Any] = {}
        # Goal-driven runs (server/engine/agent_loop.py) additionally build a
        # workflow.json: the persona, the use case, the milestone plan and one
        # entry per captured screen. That file is the handover to manual
        # generation, and it is self-contained -- a manual can be rebuilt from
        # it without the live application, and it can be replayed as a
        # deterministic script without the model.
        self.workflow: Dict[str, Any] = {}
        self.agent_steps: List[Dict[str, Any]] = []

    def start_run(self, app_url: str, persona: Optional[str], test_data: Dict[str, Any], step_titles: List[str]):
        self.meta = {
            "run_id": self.run_id,
            "app_url": app_url,
            "persona": persona,
            "test_data": test_data,
            "planned_steps": step_titles,
            "started_at": datetime.utcnow().isoformat(),
        }
        self._write_manifest()

    def record_step(
        self,
        index: int,
        title: str,
        snapshot: Dict[str, Any],
        actions: List[Dict[str, Any]],
        outcome: str,
        reached: bool,
    ) -> Optional[str]:
        """Persist one step's screenshot, page state and action trail.
        Returns the screenshot path (None if it couldn't be written)."""
        stem = f"step_{index:03d}_{_safe(title)}"
        screenshot_path = None

        b64 = snapshot.get("screenshot_b64") or ""
        if b64:
            screenshot_path = os.path.join(self.dir, f"{stem}.png")
            try:
                with open(screenshot_path, "wb") as f:
                    f.write(base64.b64decode(b64))
            except Exception:
                screenshot_path = None

        html = snapshot.get("html") or ""
        if html:
            try:
                with open(os.path.join(self.dir, f"{stem}.html"), "w", encoding="utf-8") as f:
                    f.write(html)
            except Exception:
                pass

        record = {
            "index": index,
            "title": title,
            "url": snapshot.get("url", ""),
            "page_title": snapshot.get("title", ""),
            "aria_tree": snapshot.get("aria_tree", ""),
            "elements": snapshot.get("elements", []),
            "actions": actions,
            "outcome": outcome,
            "reached": reached,
            "screenshot_path": screenshot_path,
            "captured_at": datetime.utcnow().isoformat(),
        }
        try:
            with open(os.path.join(self.dir, f"{stem}.json"), "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2)
        except Exception:
            pass

        # Keep the in-memory copy light: the caller only needs the summary,
        # and aria_tree/elements/html can be large per step.
        self.steps.append({
            "index": index,
            "title": title,
            "url": record["url"],
            "outcome": outcome,
            "reached": reached,
            "screenshot_path": screenshot_path,
            "actions": actions,
        })
        self._write_manifest()
        return screenshot_path

    # ── Goal-driven runs ─────────────────────────────────────────────────

    def start_agent_run(
        self,
        app_url: str,
        persona: Optional[str],
        use_case: str,
        brief: Dict[str, Any],
        test_data: Dict[str, Any],
    ):
        """Open both manifests: run.json (shared with the document-driven
        pipeline) and workflow.json (the goal-driven evidence record)."""
        self.start_run(app_url, persona, test_data, [m["name"] for m in brief.get("milestones", [])])
        self.workflow = {
            "run_id": self.run_id,
            "persona": persona,
            "use_case": use_case,
            "app_url": app_url,
            "brief": brief,
            "test_data": test_data,
            "outcome": "running",
            "reason": "",
            "milestones": brief.get("milestones", []),
            "started_at": datetime.utcnow().isoformat(),
        }
        self._write_workflow()

    def record_agent_step(
        self,
        index: int,
        milestone: str,
        screen_label: str,
        snapshot: Dict[str, Any],
        actions: List[Dict[str, Any]],
        verified: bool = True,
    ) -> Optional[str]:
        """Persist one screen and the actions performed on it.

        Delegates the files (PNG/HTML/JSON) to record_step so both pipelines
        write identical artifacts on disk, then adds the goal-driven view of
        the same step to workflow.json.
        """
        screenshot_path = self.record_step(
            index=index,
            title=screen_label,
            snapshot=snapshot,
            actions=actions,
            outcome=milestone or "captured",
            reached=verified,
        )
        self.agent_steps.append({
            "step": index,
            "milestone": milestone,
            "screen_label": screen_label,
            "url": snapshot.get("url", ""),
            "screenshot": os.path.basename(screenshot_path) if screenshot_path else None,
            "screenshot_path": screenshot_path,
            "verified": verified,
            "actions": [
                {
                    "action": a.get("action", ""),
                    "target": a.get("target", ""),
                    "value": a.get("value", ""),
                    "ok": a.get("ok", False),
                    "error": a.get("error", ""),
                    "reasoning": a.get("reasoning", ""),
                }
                for a in actions
            ],
            "captured_at": datetime.utcnow().isoformat(),
        })
        self._write_workflow()
        return screenshot_path

    def finish_agent_run(
        self,
        outcome: str,
        reason: str,
        milestones: List[Dict[str, Any]],
        step_count: int = 0,
    ):
        self.workflow.update({
            "outcome": outcome,
            "reason": reason,
            "milestones": milestones,
            "action_count": step_count,
            "screen_count": len(self.agent_steps),
            "finished_at": datetime.utcnow().isoformat(),
        })
        self._write_workflow()
        self.finish_run("completed" if outcome == "achieved" else outcome, reason)

    def _write_workflow(self):
        if not self.workflow:
            return
        try:
            with open(os.path.join(self.dir, "workflow.json"), "w", encoding="utf-8") as f:
                json.dump({**self.workflow, "steps": self.agent_steps}, f, indent=2)
        except Exception:
            pass

    def finish_run(self, status: str, error: str = ""):
        self.meta["status"] = status
        self.meta["error"] = error
        self.meta["finished_at"] = datetime.utcnow().isoformat()
        self.meta["reached_count"] = sum(1 for s in self.steps if s["reached"])
        self.meta["total_steps"] = len(self.steps)
        self._write_manifest()

    def _write_manifest(self):
        try:
            with open(os.path.join(self.dir, "run.json"), "w", encoding="utf-8") as f:
                json.dump({**self.meta, "steps": self.steps}, f, indent=2)
        except Exception:
            pass
