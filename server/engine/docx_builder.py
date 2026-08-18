"""
Assembles a .docx directly from persona-adapted sections (see
server/engine/generator.py's adapt_section_for_persona), paired with their
original docx_walker.py sections for image/table lookups.

Builds the document natively with python-docx (real heading levels, real
List Bullet/List Number styles, real inline images) instead of round-
tripping through markdown and a regex line-parser -- this is what lets the
output actually look like a properly formatted Word document rather than
"a markdown file saved as .docx".
"""
import os
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional

import docx
from docx.shared import Inches, Pt


def _collect_images(original_section: Dict[str, Any]) -> List[str]:
    return [b["path"] for b in original_section["blocks"] if b["type"] == "image"]


def _collect_tables(original_section: Dict[str, Any]) -> List[List[List[str]]]:
    return [b["rows"] for b in original_section["blocks"] if b["type"] == "table"]


def _add_table(doc, rows: List[List[str]]):
    if not rows:
        return
    col_count = max(len(row) for row in rows)
    table = doc.add_table(rows=len(rows), cols=col_count)
    table.style = "Table Grid"
    for r_idx, row in enumerate(rows):
        for c_idx, cell_text in enumerate(row):
            table.cell(r_idx, c_idx).text = cell_text


def _add_image_with_caption(doc, path: str, caption: str):
    if not path or not os.path.exists(path):
        return
    try:
        run = doc.add_paragraph().add_run()
        run.add_picture(path, width=Inches(5.5))
    except Exception:
        return
    if caption:
        cap_run = doc.add_paragraph().add_run(caption)
        cap_run.italic = True
        cap_run.font.size = Pt(10)


def _add_documentation_gaps_section(doc, documentation_gaps: List[str]):
    """Appendix flagging business-knowledge capabilities (from the RAG context
    server/engine/context_builder.py retrieved) that weren't reflected in the
    UI evidence used to generate this document -- surfaces mismatches
    between what policy/SOP docs describe and what the application actually
    shows, instead of silently fabricating or silently dropping them."""
    if not documentation_gaps:
        return
    doc.add_page_break()
    doc.add_heading("Documentation Gaps", level=1)
    doc.add_paragraph(
        "The knowledge base describes the following, but they weren't reflected in the "
        "application evidence (source document or live capture) used to generate this document:"
    )
    for gap in documentation_gaps:
        doc.add_paragraph(gap, style="List Bullet")


def build_docx_from_sections(
    topic: str,
    persona: Optional[str],
    adapted_sections: List[Dict[str, Any]],
    original_sections: List[Dict[str, Any]],
    documentation_gaps: Optional[List[str]] = None,
) -> str:
    """
    Build a .docx natively from persona-adapted sections. `adapted_sections`
    and `original_sections` must be parallel (same length, same order) --
    `original_sections[i]` is the docx_walker section that
    `adapted_sections[i]` was adapted from, used here to resolve image
    indices back to real files and to append that section's original
    tables verbatim. Returns the temp file path of the saved .docx.
    """
    doc = docx.Document()

    doc.add_heading(topic, level=0)
    today = datetime.utcnow().strftime("%B %d, %Y")
    doc.add_paragraph().add_run(f"Date: {today}").bold = True
    if persona:
        doc.add_paragraph().add_run(f"Prepared for: {persona}").italic = True

    first_section = True
    for adapted, original in zip(adapted_sections, original_sections):
        level = max(1, min(4, original.get("level", 2)))

        if level == 1 and not first_section:
            doc.add_page_break()
        first_section = False

        heading_text = adapted.get("heading") or original.get("heading") or ""
        doc.add_heading(heading_text, level=level)

        images = _collect_images(original)

        for block in adapted.get("blocks", []):
            btype = block.get("type")
            text = (block.get("text") or "").strip()

            if btype == "paragraph" and text:
                doc.add_paragraph(text)
            elif btype == "bullet" and text:
                doc.add_paragraph(text, style="List Bullet")
            elif btype == "numbered" and text:
                doc.add_paragraph(text, style="List Number")
            elif btype == "subheading" and text:
                try:
                    sub_level = int(block.get("level", level + 1))
                except (TypeError, ValueError):
                    sub_level = level + 1
                sub_level = max(level + 1, min(sub_level, 9))
                doc.add_heading(text, level=sub_level)
            elif btype == "image":
                idx = block.get("index")
                if isinstance(idx, int) and 0 <= idx < len(images):
                    _add_image_with_caption(doc, images[idx], block.get("caption", ""))

        for rows in _collect_tables(original):
            _add_table(doc, rows)

        doc.add_paragraph()

    _add_documentation_gaps_section(doc, documentation_gaps or [])

    fd, temp_path = tempfile.mkstemp(suffix=".docx")
    os.close(fd)
    doc.save(temp_path)
    return temp_path
