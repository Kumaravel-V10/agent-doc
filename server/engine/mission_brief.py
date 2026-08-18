"""
Mission brief — turns "persona + use case" into the business context and the
milestone plan the browser agent carries with it for the whole run.

This is the structural difference between this pipeline and the older
document-driven one. There, RAG ran *after* the walk
(server/engine/context_builder.py, once per finished section) purely to
explain what had already been captured, so retrieved knowledge could never
influence a single click. The agent had no way to act on a rule like "book
economy for this persona" because it never saw it while deciding.

Here retrieval happens ONCE, up front, and the result rides along in every
decision prompt. Two things come out of it:

  * business context -- rules, terminology and prerequisites the agent should
    honour while choosing between options on screen;
  * milestones -- a coarse plan (5-10 named checkpoints) that gives the run a
    spine, a place to attribute each captured screen to, and a natural unit
    for per-milestone step budgets.

The milestones are a PLAN, not a script: the agent may complete them out of
order or discover the app disagrees with them. The goal evaluator
(generator.evaluate_goal_progress) decides what was actually achieved --
never this module.

Retrieval failure is never fatal. A run with no knowledge base still gets a
usable brief built from the use case alone; it just won't know the policy.
"""
from typing import Any, Dict, List, Optional


def _retrieve_context(
    persona: Optional[str],
    use_case: str,
    retriever,
    top_k: int,
) -> List[Dict[str, Any]]:
    """Gather candidate business-knowledge chunks for the mission.

    Three deliberately different queries rather than one: the persona query
    finds role-specific policy, the bare use case finds process/how-to
    material, and the explicit rules query surfaces constraint tables that
    rarely share vocabulary with either. Results are fused by dedupe, not by
    score -- the writer downstream judges relevance, this only has to find
    candidates.
    """
    queries = [q for q in [
        f"{persona} {use_case}".strip() if persona else "",
        use_case,
        f"{use_case} policy rules constraints requirements eligibility",
    ] if q]

    seen: set = set()
    context: List[Dict[str, Any]] = []

    for query in queries:
        try:
            results = retriever.retrieve(query, top_k, "hybrid")
        except Exception:
            continue

        for chunk in results:
            nested = chunk.get("chunk", {}) if isinstance(chunk.get("chunk"), dict) else {}
            text = chunk.get("text") or nested.get("text", "")
            if not text or not text.strip():
                continue

            chunk_id = chunk.get("chunk_id") or nested.get("chunk_id") or text[:120]
            if chunk_id in seen:
                continue
            seen.add(chunk_id)

            context.append({
                "source_file": chunk.get("source_file") or nested.get("source_file") or "unknown",
                "page_num": chunk.get("page_num") or nested.get("page_num") or 1,
                "text": text,
            })
            if len(context) >= top_k:
                return context

    return context


def _fallback_brief(use_case: str, persona: Optional[str]) -> Dict[str, Any]:
    """The brief a run gets when there is no knowledge base and the planning
    call failed. One milestone -- the mission itself -- is enough for the loop
    to function; it just runs without a plan or any policy awareness."""
    return {
        "summary": f"Complete this task in the application: {use_case}",
        "persona": persona or "",
        "use_case": use_case,
        "rules": [],
        "terminology": [],
        "prerequisites": [],
        "milestones": [{"name": use_case[:80], "success_signal": "The task is visibly complete."}],
        "sources": [],
        "degraded": True,
    }


async def build_mission_brief(
    persona: Optional[str],
    use_case: str,
    app_url: str,
    retriever,
    generator,
    top_k: int = 8,
) -> Dict[str, Any]:
    """
    Build the brief the agent carries for the whole run.

    Returns {summary, persona, use_case, rules[], terminology[],
    prerequisites[], milestones[{name, success_signal}], sources[],
    degraded}. `degraded` marks a brief built without the planning call, so
    callers can say so rather than silently running blind.
    """
    context = _retrieve_context(persona, use_case, retriever, top_k)

    try:
        brief = await generator.build_mission_brief(persona, use_case, app_url, context)
    except Exception:
        return _fallback_brief(use_case, persona)

    if not brief.get("milestones"):
        brief["milestones"] = _fallback_brief(use_case, persona)["milestones"]

    brief["persona"] = persona or ""
    brief["use_case"] = use_case
    brief["sources"] = sorted({c["source_file"] for c in context if c.get("source_file")})
    brief.setdefault("degraded", False)
    return brief


def render_for_prompt(brief: Dict[str, Any], limit: int = 1800) -> str:
    """Flatten the brief into the compact block injected into every decision
    prompt. Kept short on purpose -- it is re-sent on every single step, so
    its size multiplies across the whole run."""
    if not brief:
        return ""

    parts: List[str] = []
    if brief.get("summary"):
        parts.append(brief["summary"])

    for label, key in (
        ("Business rules to honour", "rules"),
        ("Terminology", "terminology"),
        ("Prerequisites", "prerequisites"),
    ):
        items = [str(x) for x in (brief.get(key) or []) if str(x).strip()]
        if items:
            parts.append(f"{label}:\n" + "\n".join(f"- {x}" for x in items[:6]))

    return "\n\n".join(parts)[:limit]
