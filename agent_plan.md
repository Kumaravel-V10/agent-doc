# Plan: Goal-Driven Browser Agent → Persona User Manual

## Status

- [x] **Phase 1 — mission brief.** `server/engine/mission_brief.py`, `generator.build_mission_brief()`
- [x] **Phase 2 — agent loop.** `server/engine/agent_loop.py`, `generator.decide_agent_action()`, `generator.evaluate_goal_progress()`, shared `browser_agent.fingerprint()` / `screen_label()`
- [x] **Phase 3 — evidence schema.** `UIEvidenceStore.start_agent_run/record_agent_step/finish_agent_run` → `workflow.json`
- [x] **Endpoint.** `POST /api/agent/start`, `GET /api/agent/{run_id}/workflow` (progress reuses `/api/manual/{run_id}/stream`)
- [x] **Safety gate** (pulled forward from #5): payment/deletion denylist + same-origin `goto` guard, both off by default via `allow_destructive`
- [ ] **Phase 4 — manual generation from `workflow.json`**
- [ ] **Phase 5 — UI**
- [ ] Validation against the live UAT app (not yet run — see "Verified so far")

### Verified so far
Both suites run offline against a scripted fake app and fake generator:
`test_agent_loop.py` — 9 actions → 4 captured screens, 4 evaluator calls (not 9), "Pay now" blocked and never dispatched to the page, `workflow.json` well-formed.
`test_agent_guards.py` — inert clicks → `no_progress` at 4; premature "done" → `done_disputed` at 3; `give_up`; evaluator `blocked`; milestone budget → both abandoned; step budget → stops exactly at `max_steps`.
**No run against the real application yet** — that needs credentials and a decision on `allow_destructive`.


## 1. Where the current code already matches this design

| Your diagram | Exists today | File |
|---|---|---|
| Observe (snapshot + screenshot) | ✅ solid — every interactive element stamped with `data-agent-ref`, aria tree, PNG | `server/engine/browser_agent.py` |
| Act via Playwright | ✅ ref-addressed, returns real Playwright error text | `browser_agent.act()` |
| Store evidence | ✅ per-step PNG + HTML + JSON + manifest on disk | `server/engine/ui_evidence.py` |
| RAG context | ✅ but only at *write* time, not *decision* time | `server/engine/context_builder.py` |
| AI writes manual from screenshot | ✅ vision prompt that trusts the screen over stale text | `generator.adapt_section_from_screenshot` |
| Live progress to UI | ✅ SSE job machinery + base64 screenshots streamed | `server/main.py` `/api/manual/*` |
| Human fallback recording | ✅ stability-fingerprint capture while a person drives | `server/engine/session_recorder.py` |

**The observe/act/evidence layer is already good.** Don't rebuild it.

## 2. The actual gap

Today the run is **document-driven**, not **goal-driven**:

- `workflow_runner.run_workflow()` takes `sections` from an existing `.docx` and tries to reach each one. `/api/manual/start` hard-rejects a request with no `doc_ids` ("A base document is required — it supplies the workflow step order").
- The agent declares its own success: `decide_navigation_action` returns `"done"`, and that same self-assessment picks the screenshot. `screen_matcher.py` exists *entirely* to clean up after that — its docstring says the search screen ended up under "Payment". **A separate goal evaluator fixes this at the root instead of downstream.**
- RAG never influences a decision. `retrieve_business_context` runs after the walk, per section, at writing time. Your "economy fare per policy" example is impossible in the current shape.
- Budget is per-step (`max_actions=8`), with no global `MAX_STEPS` and no progress detector.

So: keep the plumbing, replace the driver.

## 3. Target architecture

```
persona + use_case + app_url + (optional) reference doc
        │
        ▼
  MISSION BRIEF        ← RAG runs ONCE, up front (new)
  policies, terminology, constraints, milestone list
        │
        ▼
┌─────────────────────────────────────────┐
│  AGENT LOOP  (max_steps + no-progress)  │
│   snapshot → decide → act → snapshot     │
│      → verify (cheap fingerprint diff)   │
│      → capture (only on state change)    │
│      → evaluate goal (separate call)     │
└──────────────────┬──────────────────────┘
                   ▼
          workflow.json + PNGs
                   │
        ┌──────────┴──────────┐
   no reference doc      reference doc given
   milestones = TOC      screen_matcher maps screens → sections
        └──────────┬──────────┘
                   ▼
      per-step RAG + vision write-up → build_docx_from_sections
```

## 4. Build phases

### Phase 1 — Mission brief (RAG before, not after)
**New:** `server/engine/mission_brief.py`, `generator.build_mission_brief()`

One retrieval pass keyed on `persona + use_case` → a compact brief (target ≤1200 tokens) containing: business rules that constrain choices, domain terminology, prerequisites, and a **milestone list** (5–10 named checkpoints, e.g. `Sign in → Search flights → Select fare → Passenger details → Seats → Payment → Confirmation`).

The brief is injected into *every* decide call. This is what makes "select economy per corporate policy" possible.

Reuses `retriever.retrieve(query, k, "hybrid")` unchanged.

### Phase 2 — The agent loop
**New:** `server/engine/agent_loop.py` (parallel to `workflow_runner.py`, does not replace it yet)

State: `mission`, `milestones[]`, `current_milestone`, `history[]` (compact action trail), `step_count`, `no_progress_count`.

Per iteration:
1. `browser_agent.snapshot(page)` — unchanged.
2. `generator.decide_agent_action(...)` → `{action, ref, value, reasoning, milestone, expect}`. `expect` is a one-line prediction ("the results list should appear") — cheap, and it makes verification meaningful.
3. `browser_agent.act(page, decision)` — unchanged.
4. Re-snapshot.
5. **Verify (cheap first):** fingerprint the aria tree before/after. Promote `_fingerprint()` out of `session_recorder.py` into `browser_agent.py` and share it. Unchanged screen + an action that claimed to navigate ⇒ `no_progress_count += 1`. Only escalate to an LLM verify when the fingerprint changed but `expect` looks unmet.
6. **Capture:** write a screenshot only when the fingerprint changed, plus always at each milestone completion. Fill sequences (origin/destination/DD/MMM/YYYY) collapse into one documented step with sub-actions listed — otherwise the manual is 40 near-identical PNGs of a form filling up.
7. **Goal evaluator:** `generator.evaluate_goal_progress(mission, milestones, history, snapshot)` → `{achieved, milestone_completed, blocked, reason}`. **Separate call from the one that acts.** Run it when the fingerprint changed or every 3 steps — not every step (cost).

Stop on: `achieved` · `step_count >= MAX_STEPS` · `no_progress_count >= 4` · `blocked` · wall-clock ceiling.

### Phase 3 — Evidence schema
Extend `UIEvidenceStore` with `record_agent_step()` and a `workflow.json`:

```json
{
  "persona": "Business Traveller",
  "use_case": "Book a flight from Chennai to Singapore",
  "outcome": "achieved | max_steps | blocked | no_progress",
  "milestones": [{"name": "Search flights", "completed": true, "step_range": [3, 7]}],
  "steps": [{
    "step": 4, "milestone": "Search flights", "screen_label": "Flight search",
    "url": "...", "screenshot": "step_004_flight_search.png", "verified": true,
    "actions": [{"action": "fill", "target": "From", "value": "Chennai", "ok": true}]
  }]
}
```

Keep the existing `run.json` manifest writing intact so nothing downstream breaks.

### Phase 4 — Manual generation from evidence
**New:** `generator.write_manual_from_workflow()`

- One section per captured step; heading from milestone + screen label.
- Body written from the screenshot — reuse the `adapt_section_from_screenshot` vision prompt, re-pointed from "adapt this existing section" to "document this step".
- Per-step RAG via existing `retrieve_business_context`, keyed on milestone/screen label instead of a docx section.
- `documentation_gaps` mechanism kept as-is.
- Feeds straight into the existing `build_docx_from_sections` — no change needed there.

**Reference doc becomes optional.** With one: `screen_matcher.match_screens_to_sections` preserves the customer's existing manual structure. Without: the milestone list *is* the structure. Both paths converge on the same `(adapted_sections, original_sections)` pair.

### Phase 5 — API + UI
`POST /api/agent/start` reusing `_new_manual_job` / `_emit_job_event` / `/stream` — that machinery already streams `step_start`/`step_done` with base64 screenshots into `Generator.jsx`. Add event types `milestone`, `verify`, `goal_check`. Frontend: replace the required base-document field with **persona + use case**; `doc_ids` becomes "knowledge base scope" (optional).

## 5. Decisions I'd make differently from the sketch

1. **`MAX_STEPS = 30` is too low.** A real booking flow is legitimately 35–50 actions (login ~5, search form 6–8 fields, results, passenger form 10+, seats, payment, confirm). Recommend **60 global + 12 per milestone**, with the no-progress detector as the real guard. A step cap stops runaways; it shouldn't be what stops normal runs.
2. **Screenshot on state change, not per action.** Otherwise the manual is unreadable and the PNG count explodes.
3. **Goal evaluator must be a separate LLM call from the actor.** Same call = same bias, which is the documented failure this codebase already hit.
4. **Login stays deterministic.** `browser_agent.login()` is hardcoded to Amadeus Nevio's Simple Auth form. Keep it as a pre-step (cheap, reliable), make the selectors config-driven, and fall back to the agent loop if it fails — don't burn vision calls on a form you already know.
5. **Guardrails on a live app.** A goal-driven agent *will* eventually click Pay / Submit / Delete. Needs an action denylist (regex on element name), a UAT-URL allowlist, and an optional "pause for human confirmation" event over the existing SSE channel. This is not optional if it ever points at anything but UAT.
6. **Emit a replay script.** `workflow.json` holds the full decision trail — generating a deterministic Playwright script from it means regenerating the manual later costs zero LLM navigation calls.
7. **Keep `session_recorder.py`.** Best hybrid: agent runs, gets stuck (captcha, real inventory, payment), emits `blocked`, hands the wheel to a human for the rest of the same session.

## 6. Risks

- **Test data is the real gate.** The booking flow only opens up if the search returns inventory — `record_manual.py`'s docstring says exactly this, and `workflow_runner.py`'s says 24 of 25 sections failed because downstream tabs render `[disabled]` until then. Add a pre-flight check that the search returns results before spending the step budget.
- **Cost:** ~1 vision decide per action + 1 evaluate per state change ≈ 60–80 vision calls per run.
- **Confident-but-wrong success** is the known failure mode here; the evaluator plus retained `screen_matcher` are the two independent defenses.
- SPA re-renders invalidating refs are already handled (re-snapshot after every action).

## 7. Sequencing

1. Phase 1 + 2 behind `/api/agent/start`, validated on the existing UAT app with one persona and one use case, output = `workflow.json` only.
2. Phase 3 + 4 — manual generation from that evidence, no reference doc.
3. Reference-doc path re-attached via `screen_matcher`.
4. Phase 5 UI.
5. Guardrails (#5) before this points at anything non-UAT.
