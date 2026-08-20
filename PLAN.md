# Nevio Document Studio — Build Plan

**Goal.** One application. The user picks a document type (**User Manual** or **Release Notes**),
gives a persona and a scope, and the app drives the live Amadeus Nevio Service Center UI in a
real browser, loops through the flow, captures screenshots, and assembles a finished `.docx`
that reads like a human technical writer produced it — every technical term explained, every
explanation anchored to the screenshot that proves it.

**Decisions taken** (2026-08-18): release notes get their own **live, feature-scoped** agent run;
the frontend strips to the **generate screen only**, with ingestion via `import_docs.py`; build
order starts with the **knowledge base and the assembler**, with GPT-5 dropped in behind the model
router once the endpoint and deployment name are available.

---

## 0. Where the code actually stands today

Verified by reading the repo, not assumed.

| Layer | State | Files |
|---|---|---|
| Browser observe / act / evidence | **Done and good** — every interactive element stamped `data-agent-ref`, aria tree + PNG per step, real Playwright error text returned | `browser_agent.py`, `ui_evidence.py` |
| Mission brief (RAG *before* the run) | **Done** — persona + use case to business rules + 5–10 milestones | `mission_brief.py`, `generator.build_mission_brief()` |
| Goal-driven agent loop | **Done** — decide/act/verify/capture, fingerprint diff, separate goal evaluator, no-progress + step budgets, payment denylist, same-origin guard | `agent_loop.py` |
| Evidence schema `workflow.json` | **Done** — milestones, per-step screen label, actions, outcome | `ui_evidence.start_agent_run` / `record_agent_step` / `finish_agent_run` |
| API `POST /api/agent/start`, `GET /api/agent/{id}/workflow`, SSE `/api/manual/{id}/stream` | **Done** | `main.py:1060`, `main.py:1077`, `main.py:1088` |
| **Manual written from `workflow.json`** | **MISSING** — this is the hole | — |
| **Release notes written from `workflow.json`** | **MISSING** | — |
| **Template fidelity** (real SCUI heading tree, figure captions, tables) | **Partial** — `docx_builder` emits flat sections | `docx_builder.py` |
| **Frontend for the agent run** | **MISSING** — `Generator.jsx` still drives the *old* document-driven path and hard-requires a base doc | `Generator.jsx` |
| Knowledge base | **Broken** — 10 doc records for 2 files, 8 failed; xlsx never ingested; no chunk metadata | `data/documents.json` |

**Do not rebuild the browser layer.** The gap is: evidence to document, and the UI around it.

---

## 1. Knowledge base plan

### 1.1 The three sources have three different jobs — keep them apart

Today all three would land in the same vector index and compete. They must not.

| Source | Role | How it is used |
|---|---|---|
| `SCUI_Manual_v2.0 (6).docx` | **Template + baseline prose** | Structure parsed by `docx_walker` into a heading skeleton (H1 to H5, 14 tables, figure captions). Registered `doc_role=template_manual`. Its *prose* is separately chunked as `doc_role=knowledge` so generated text can reuse real product wording. |
| `SCUI_Release_Notes_v1.0 (1).docx` | **Template + terminology law** | Skeleton to `doc_role=template_release_notes`. Its "How to read this document" section is a *rules* source: Feature types (Mandatory / Optional), Feature qualifications (Baseline / Premium), Activation types (Activated by default / Configuration update required / Chargeable configuration update required), Configuration types (Airline self-service / Amadeus support), and the request channels (Work Order, Change Proposal, Service Request, Propose a change, Airline Order Online). Every generated release-note entry **must** classify itself against these four axes. |
| `Drop1-Final Consolidated US 5.xlsx` | **Feature register + acceptance criteria** | Sheet `User_Stories` = `Amadeus Feature Reference / Story ID / Summary / Description / Acceptance Criteria / Feature / Remarks`. Sheet `Drop1-Overview` maps `F1.x` to `SC_F2_x` to feature name to increment/drop status. This is the **scope authority**: what belongs in Drop 1 release notes, and the acceptance criteria that make explanations factually correct. |

### 1.2 Work items

1. **xlsx ingestion.** `document_parser.py` handles pdf/docx/txt/md only — the spreadsheet is not in
   the knowledge base at all today. Add a row-aware xlsx parser: one chunk per user story, carrying
   `feature_id` (`F1.1`), `amadeus_ref` (`SC_F2_1`), `story_id` (`US -1`), `feature` (`Search`), and
   `status` (`Drop1` / `Planned in Drop2`). Acceptance criteria stay attached to their story — that
   text is the business-rule ground truth for both document types.
2. **Chunk metadata.** Every chunk gets `doc_role`, `heading_path`
   (`Create Order > Search Panel > Trip Type`), and `feature_id` where known. Retrieval then becomes
   *targeted*: documenting the Select Offer screen queries `heading_path ~ "Select Offer"` or
   `feature_id in (F1.3)` instead of hoping cosine similarity lands on the right chunk.
3. **Fix the index.** `data/documents.json` holds 10 records for 2 files — 8 failed (401s, then
   `could not broadcast input array from shape (3072,) into shape (384,)`). Wipe and re-ingest once,
   cleanly. Pin `EMBEDDING_DIM=3072` and make `vector_store` raise a named error on dimension
   mismatch instead of surfacing a numpy broadcast error. Extend `cleanup_kb.py` to dedupe by
   filename + content hash.
4. **A feature register API.** `GET /api/features` reads the xlsx and returns the Drop 1 feature
   list. The Release Notes screen renders it as a checklist. Release-note scope is then derived from
   the customer's own backlog rather than invented by a model.

---

## 2. One run, two documents

The insight that keeps this simple: **both document types are assembled from the same evidence.**
One agent run over the live app produces `workflow.json` plus step PNGs. Only assembly differs.

```
              persona + scope + document type
                        |
                        v
        MISSION BRIEF  (mission_brief.py — exists)
        business rules . terminology . milestones
                        |
                        v
        AGENT LOOP  (agent_loop.py — exists)
        snapshot -> decide -> act -> verify -> capture -> evaluate
                        |
                        v
              workflow.json + step PNGs
                        |
          +-------------+-------------+
          v                           v
   MANUAL ASSEMBLER            RELEASE-NOTES ASSEMBLER
   milestone -> H2/H3          feature_id -> H2/H3
   step -> task section        classify on the four axes
   SCUI manual skeleton        SCUI release-note skeleton
          +-------------+-------------+
                        v
              annotate -> glossary -> docx
```

**Milestone source differs by document type** — this matters more than it looks:

- **Manual**: milestones come from the persona's journey
  (`Sign in -> Search flights -> Review offers -> Select offer -> Passenger details -> Seats & services -> Order confirmation`),
  cross-checked against the SCUI manual's real H2 tree so the output slots into the customer's
  existing structure.
- **Release Notes**: milestones come from the **selected feature IDs**. The agent's job is not to
  complete a booking — it is to reach and photograph each feature's screen. Shorter runs, tighter
  budget, and the "Functional description" is written against that feature's acceptance criteria.

---

## 3. The quality bar: understandable by a business user

This is the part that decides whether the output is worth anything. Four concrete mechanisms.

### 3.1 Annotated screenshots — the single biggest win

Playwright already knows the bounding box of the element the agent acted on. Today it is discarded.
Keep it, and draw on the PNG: a coloured rectangle around the target, a numbered badge, an arrow.
The prose then reads "**(1)** Select **Round Trip**" and the reader's eye lands in the right place.

A raw full-page screenshot with a paragraph underneath is exactly what makes generated manuals feel
machine-made. A callout is what makes them feel written. This is the difference between the two
outputs, and it is cheap — the data is already in hand.

*New:* `server/engine/annotator.py` (Pillow).

### 3.2 Jargon detection and explain-on-first-use

Nevio prose is dense with `PTC`, `O&D`, `CFF`, `FFP`, `PNR`, `SSR`, `EMD`, `ARD`, `LSS`, `ATPCO`.
A business user does not know these. One pass over the assembled draft: detect terms against a
glossary built from the manual's terminology, the release-note terminology section, and the xlsx;
expand on first use ("passenger type code (PTC) — the IATA code for a traveller category, ADT for
adult"); and emit an **Appendix: Glossary**. Deterministic pass, not a model guess.

### 3.3 Persona voice contract and a review pass

Each persona gets an explicit contract injected into every write call. A final review pass scores
each section against that contract and rewrites the failures.

| Persona | Writing for | Rules |
|---|---|---|
| Service Desk Agent | someone doing the task right now | imperative steps, field-level detail, error messages and the fix, click and keyboard specifics |
| Business User | someone deciding or approving | outcome first, why the step exists, business-rule and policy framing, no selector-level detail |
| Airline Product Owner (release notes) | someone planning activation | benefit, activation type, configuration effort, who must act |

### 3.4 Honest gaps

The `documentation_gaps` mechanism already exists — keep it. If the agent could not reach a screen,
the document says so in a flagged box rather than inventing the screen. That single behaviour is
what makes the output trustworthy enough to put in front of a customer.

---

## 4. Frontend: strip to one screen

**Remove:** `Dashboard.jsx`, `Chat.jsx`, `Search.jsx`, `Upload.jsx`, the sidebar nav in
`Layout.jsx`, and the view-switch in `App.jsx`. Knowledge-base ingestion moves to the existing
`import_docs.py` script — it is an operator task, not a daily user task.

**Keep the corresponding backend endpoints** (`/api/chat`, `/api/search`, `/api/upload`). They cost
nothing to leave in place, and `import_docs.py` needs `/api/upload`.

**The new single screen**, four steps in one column:

1. **Document type** — two large cards: *User Manual* / *Release Notes*. Everything below adapts.
2. **Audience and scope** — persona dropdown; then either a use-case field (manual) or the feature
   checklist from `GET /api/features` (release notes).
3. **Live application** — URL, sign-in name / email / office, test data (origin, destination, dates,
   passengers, trip type). Collapsed by default with sensible defaults. The existing warning that
   later screens stay disabled until a search returns inventory stays, because it is true.
4. **Run** — a live evidence panel: milestone checklist ticking green, screenshots streaming in as
   they are captured, current action described in plain language. Then preview and
   **Download .docx**.

Dead weight to delete from `Generator.jsx` during the rewrite: the base-document requirement, the
"Capture fresh screenshots" checkbox (always on now), and the five unused style options
(`summary`, `report`, `analysis`, `explanation`, `tutorial`).

---

## 5. GPT-5 wiring

Three distinct model roles, three env vars, one router — so swapping models is a config change.

| Role | Called from | Env | Why separate |
|---|---|---|---|
| **Navigate / decide** | `decide_agent_action`, `evaluate_goal_progress` | `NAVIGATION_MODEL` *(exists)* | vision plus reasoning; the expensive, quality-critical call |
| **Write** | section drafting and adaptation | `WRITER_MODEL` *(new)* | long-form prose; may differ from the navigator |
| **Embed** | `embedding_engine` | `EMBEDDING_MODEL` *(exists)* | Azure `text-embedding-3-large`, 3072-d |

`server/engine/model_router.py` absorbs the GPT-5 API differences in one place
(`max_completion_tokens` vs `max_tokens`, reasoning-effort parameter, temperature constraints) so no
call site needs to know which model family it is talking to.

---

## 6. Build sequence

| # | Deliverable | Touches |
|---|---|---|
| 1 | **KB rebuild** — xlsx parser, chunk metadata, clean re-ingest, dimension guard, `GET /api/features` | `document_parser`, `chunker`, `vector_store`, `cleanup_kb`, `main` |
| 2 | **Model router** — GPT-5 wiring, three roles | `model_router` (new), `generator` |
| 3 | **Manual assembler** — `write_manual_from_workflow()`: milestone to heading, step to task section, per-step targeted RAG, vision write-up from the screenshot | `generator` |
| 4 | **Annotator** — bounding boxes to numbered callouts on each PNG | `annotator` (new), `agent_loop`, `ui_evidence` |
| 5 | **Template-faithful docx** — real SCUI heading tree, `Figure N:` captions, tables, front matter, TOC | `docx_builder` |
| 6 | **Glossary and persona review pass** | `generator`, `glossary.py` (new) |
| 7 | **Release-notes assembler** — feature-scoped milestones, four-axis classification, acceptance-criteria-grounded functional description | `generator`, `agent_loop` |
| 8 | **Frontend rewrite** — single screen, live evidence panel, delete the four dead views | `frontend/src/*` |
| 9 | **Live validation** — one full manual and one full release note against UAT, reviewed end to end | — |

Steps 1 and 2 unblock everything. Steps 3 to 6 make the manual good. Step 7 reuses all of it.
Step 8 is the visible product.

---

## 7. Risks, stated plainly

1. **Test data is the real gate.** The booking flow only opens if the search returns inventory —
   Passenger details, Seats and Confirmation render `[disabled]` until then, and
   `workflow_runner.py` records that 24 of 25 sections failed for exactly this reason. Add a
   pre-flight check that the search returns results *before* spending the step budget, and fail
   fast with a clear message rather than burning 60 vision calls walking a dead form.
2. **No run against the live app has happened yet.** `agent_plan.md` is explicit: both test suites
   pass offline against a scripted fake app and a fake generator. Everything downstream of step 3
   is designed against evidence whose real-world shape is unconfirmed. Step 9 is not a formality.
3. **Cost.** Roughly one vision decide per action plus one evaluate per state change — about 60 to
   80 vision calls per manual run. Release-note runs are shorter. Budget per generated document.
4. **Payment.** A goal-driven agent will reach a Pay button on a booking flow. The denylist and the
   `allow_destructive=False` default already exist. They stay off, and the UI must not expose a
   toggle that flips them casually.
5. **Confident-but-wrong success** is this codebase's known failure mode — `screen_matcher.py`
   exists entirely to clean up after it. The separate goal evaluator and the honest-gaps mechanism
   are the two independent defences. Neither is optional.
