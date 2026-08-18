"""
Screen matcher — decides which captured screen belongs to which manual
section, and is allowed to say "none of them".

This exists because of a specific failure: previously a section's image was
simply whatever the navigation agent happened to be looking at when it
declared success. Nothing ever checked that the screen actually matched the
section, so a wrong self-assessment silently produced a manual with the
search screen sitting under "Payment".

Two rules follow from that:
  1. Match on what the screen actually CONTAINS (its accessibility tree and
     the screenshot itself), not on the agent's own claim of success.
  2. An unmatched section keeps the reference document's original image.
     A missing-but-honest image is far better than a confidently wrong one.
"""
import json
from typing import Any, Dict, List, Optional


def _screen_digest(screen: Dict[str, Any], limit: int = 700) -> str:
    """Compact description of a captured screen for the matching prompt."""
    names = []
    for e in screen.get("elements", []):
        n = (e.get("name") or "").strip()
        if n and n not in names:
            names.append(n)
        if len(names) >= 25:
            break
    tree = (screen.get("aria_tree") or "")[:limit]
    return (
        f"url: {screen.get('url', '')}\n"
        f"page title: {screen.get('title', '')}\n"
        f"controls: {', '.join(names)}\n"
        f"structure:\n{tree}"
    )


def _section_digest(section: Dict[str, Any], limit: int = 320) -> str:
    body = " ".join(
        b["text"] for b in section.get("blocks", []) if b.get("type") == "paragraph"
    )[:limit]
    return f'"{section.get("heading", "")}" — {body}'


async def match_screens_to_sections(
    sections: List[Dict[str, Any]],
    screens: List[Dict[str, Any]],
    generator,
) -> Dict[int, int]:
    """
    Return {section_index: screen_index} for confident matches only.

    Sections with no good screen are simply absent from the mapping, and
    each screen is used at most once so one screenshot can't be smeared
    across several unrelated sections.
    """
    if not sections or not screens:
        return {}

    section_lines = [f"S{i}: {_section_digest(s)}" for i, s in enumerate(sections)]
    screen_lines = [
        f"--- SCREEN {i} ---\n{_screen_digest(s)}" for i, s in enumerate(screens)
    ]

    system_prompt = f"""You are matching screenshots captured from a live web application to the sections of its user manual.

MANUAL SECTIONS:
{chr(10).join(section_lines)}

CAPTURED SCREENS:
{chr(10).join(screen_lines)}

For each manual section, decide which captured screen (if any) actually SHOWS what that section documents. Judge by what the screen genuinely contains — its URL, title, controls and structure — not by superficial word overlap in the names.

Critical rules:
- It is far better to leave a section unmatched than to give it a screen that doesn't show what it describes. A wrong screenshot actively misleads the reader.
- Use each screen for at most ONE section — pick the section it fits best.
- Sections about pure documentation (purpose, scope, glossaries, appendices, rules tables) have no screen; leave them unmatched.

Respond with STRICT JSON only:
{{"matches": [{{"section": 0, "screen": 3, "confidence": "high"|"medium"|"low", "why": "short reason"}}]}}
Omit any section you cannot confidently match, and never include a match whose confidence is "low"."""

    try:
        response = await generator.client.chat.completions.create(
            model=generator.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "Match the screens to the sections."},
            ],
            temperature=0.1,
            max_completion_tokens=1500,
            response_format={"type": "json_object"},
        )
        parsed = json.loads(response.choices[0].message.content)
    except Exception:
        return {}

    mapping: Dict[int, int] = {}
    used_screens = set()
    for m in parsed.get("matches", []):
        try:
            s_idx = int(m.get("section"))
            scr_idx = int(m.get("screen"))
        except (TypeError, ValueError):
            continue
        if not (0 <= s_idx < len(sections) and 0 <= scr_idx < len(screens)):
            continue
        if str(m.get("confidence", "")).lower() == "low":
            continue
        if scr_idx in used_screens or s_idx in mapping:
            continue
        mapping[s_idx] = scr_idx
        used_screens.add(scr_idx)

    return mapping
