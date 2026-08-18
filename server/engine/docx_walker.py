"""
Walks a .docx file's TRUE reading order (paragraphs, tables, and inline
images interleaved exactly as they appear) and groups it into top-level
sections split at Heading 1 / Heading 2 boundaries.

This exists so a generator can adapt each section's language for a target
persona while keeping that section's real images and tables attached in
their original position, instead of re-synthesizing content from scattered
RAG chunks and dumping images into a disconnected end-of-document appendix.
"""
import os
import re
from typing import Any, Dict, List, Optional

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

_HEADING_STYLE_ID_RE = re.compile(r'^Heading(\d)$')
_BLIP_XPATH = './/a:blip'
_EMBED_ATTR = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed'


def _heading_level(paragraph: Paragraph) -> Optional[int]:
    """Return the heading level (1-9) for this paragraph, or None if it isn't a heading."""
    style = paragraph.style
    if style is None:
        return None
    name = style.name or ""
    if name.startswith("Heading "):
        suffix = name[len("Heading "):].strip()
        if suffix.isdigit():
            return int(suffix)
    match = _HEADING_STYLE_ID_RE.match(style.style_id or "")
    if match:
        return int(match.group(1))
    return None


def _table_to_rows(table: Table) -> List[List[str]]:
    return [[cell.text.strip() for cell in row.cells] for row in table.rows]


def _extract_paragraph_images(paragraph: Paragraph, document, out_dir: str, block_idx: int) -> List[Dict[str, Any]]:
    """Extract any images embedded in this paragraph's runs, saving them to disk
    (same on-disk convention as image_extractor.py) and returning image blocks."""
    images = []
    blips = paragraph._element.xpath(_BLIP_XPATH)

    for i, blip in enumerate(blips):
        rId = blip.get(_EMBED_ATTR)
        if not rId or rId not in document.part.related_parts:
            continue
        image_part = document.part.related_parts[rId]

        ext = "png"
        if image_part.content_type == "image/jpeg":
            ext = "jpg"
        elif image_part.content_type == "image/gif":
            ext = "gif"

        img_path = os.path.join(out_dir, f"img_b{block_idx}_{i}_{rId}.{ext}")
        if not os.path.exists(img_path):
            with open(img_path, "wb") as f:
                f.write(image_part.blob)

        images.append({"type": "image", "path": img_path})

    return images


def walk_docx_sections(filepath: str) -> List[Dict[str, Any]]:
    """
    Parse a .docx into top-level sections split at Heading 1 / Heading 2
    boundaries, preserving reading order. Each section is:
      {
        "level": 1 or 2,
        "heading": str,
        "blocks": [
          {"type": "paragraph", "text": str} |
          {"type": "subheading", "level": int, "text": str} |
          {"type": "table", "rows": [[str, ...], ...]} |
          {"type": "image", "path": str}
        ]
      }
    Heading 3+ paragraphs are kept as "subheading" blocks within their
    enclosing section (not split into their own top-level section) -- this
    keeps each unit small enough for one LLM call while preserving internal
    structure. Tables are kept verbatim as plain cell-text rows. Sections
    with no blocks (e.g. a heading immediately followed by another heading)
    are dropped.
    """
    document = docx.Document(filepath)
    base_name = os.path.basename(filepath)
    out_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data", "doc_images", base_name,
    )
    os.makedirs(out_dir, exist_ok=True)

    sections: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    def ensure_current() -> Dict[str, Any]:
        nonlocal current
        if current is None:
            # Content appearing before the document's first heading (title page,
            # front-matter lines) -- give it a distinct label so it can't collide
            # with a genuine "Introduction" heading later in the document.
            current = {"level": 1, "heading": "Front Matter", "blocks": []}
            sections.append(current)
        return current

    for block_idx, block in enumerate(document.iter_inner_content()):
        if isinstance(block, Table):
            rows = _table_to_rows(block)
            if any(any(cell for cell in row) for row in rows):
                ensure_current()["blocks"].append({"type": "table", "rows": rows})
            continue

        paragraph = block  # Paragraph
        level = _heading_level(paragraph)
        text = paragraph.text.strip()

        if level in (1, 2):
            current = {"level": level, "heading": text or f"Section {len(sections) + 1}", "blocks": []}
            sections.append(current)
        else:
            section = ensure_current()
            if level and level >= 3:
                if text:
                    section["blocks"].append({"type": "subheading", "level": level, "text": text})
            elif text:
                section["blocks"].append({"type": "paragraph", "text": text})

            for image_block in _extract_paragraph_images(paragraph, document, out_dir, block_idx):
                section["blocks"].append(image_block)

    # Drop empty sections, EXCEPT empty Heading-1s: a chapter title that's
    # immediately followed by its Heading-2 children (no body text of its own)
    # is a normal, meaningful "chapter divider" and must survive so the
    # reassembled document doesn't lose that grouping context.
    return [s for s in sections if s["blocks"] or s["level"] == 1]
