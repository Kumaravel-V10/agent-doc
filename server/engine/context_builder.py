"""
Context Builder — retrieves business-knowledge context (policies, SOPs,
FAQs, terminology, ...) relevant to one docx_walker section, kept
deliberately separate from that section's own UI evidence (its own text or
a live screenshot).

This is the "RAG = why/when" half of the architecture: UI evidence
(docx_walker sections, live Playwright screenshots) tells the generator
what the application actually does; this module tells it the business
context around that step. The two are merged downstream in
server/engine/generator.py's adapt_section_for_persona /
adapt_section_from_screenshot, with UI evidence always taking precedence --
this module's job is only to find candidate context, not to judge it.
"""
from typing import Any, Dict, List, Optional


def retrieve_business_context(
    section: Dict[str, Any],
    persona: Optional[str],
    retriever,
    exclude_source: Optional[str] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    Find business-knowledge chunks relevant to one docx_walker section for a
    persona. `exclude_source` should be the base document's own filename --
    without it, "business context" would just re-surface the manual's own
    text instead of separate policy/SOP/FAQ documents, defeating the point
    of keeping the two evidence sources separate. Returns [] on any error;
    this is supplementary context, never a reason to fail generation.
    """
    try:
        persona_label = persona or ""
        heading = section.get("heading", "")
        first_para = next(
            (b["text"] for b in section.get("blocks", []) if b.get("type") == "paragraph"), ""
        )
        query = " ".join(p for p in [persona_label, heading, first_para[:150]] if p).strip()
        if not query:
            return []

        results = retriever.retrieve(query, top_k * 2, "hybrid")

        context: List[Dict[str, Any]] = []
        seen_chunk_ids = set()
        for chunk in results:
            source = chunk.get("source_file", chunk.get("chunk", {}).get("source_file"))
            if exclude_source and source == exclude_source:
                continue

            chunk_id = chunk.get("chunk_id") or id(chunk)
            if chunk_id in seen_chunk_ids:
                continue
            seen_chunk_ids.add(chunk_id)

            text = chunk.get("text", chunk.get("chunk", {}).get("text", ""))
            if not text or not text.strip():
                continue

            context.append({
                "source_file": source or "unknown",
                "page_num": chunk.get("page_num", chunk.get("chunk", {}).get("page_num", 1)),
                "text": text,
            })
            if len(context) >= top_k:
                break

        return context
    except Exception:
        return []
