import os
import re
import pdfplumber
import docx
import markdown
from docx.table import Table
from typing import Any, Dict, List

from .backlog_parser import parse_backlog, register_to_chunks

# Chunks carry the role of the document they came from so retrieval can be
# targeted rather than purely similarity-based: writing up the Select Offer
# screen wants that screen's prose and its acceptance criteria, not a
# paragraph from the release-note boilerplate that happens to score well.
ROLE_KNOWLEDGE = "knowledge"


class DocumentParser:
    @staticmethod
    def parse(filepath: str, filename: str) -> Dict[str, Any]:
        _, ext = os.path.splitext(filename)
        ext = ext.lower()

        if ext == '.pdf':
            return DocumentParser._parse_pdf(filepath, filename)
        elif ext == '.docx':
            return DocumentParser._parse_docx(filepath, filename)
        elif ext in ['.xlsx', '.xlsm']:
            return DocumentParser._parse_xlsx(filepath, filename)
        elif ext in ['.txt', '.md']:
            return DocumentParser._parse_txt(filepath, filename)
        else:
            raise ValueError(f"Unsupported file type: {ext}")

    @staticmethod
    def _parse_pdf(filepath: str, filename: str) -> Dict[str, Any]:
        text_content = ""
        pages = []
        word_count = 0

        with pdfplumber.open(filepath) as pdf:
            for page_num, page in enumerate(pdf.pages, 1):
                page_text = page.extract_text() or ""
                text_content += page_text + "\n"
                pages.append({"page_num": page_num, "text": page_text})
                word_count += len(page_text.split())

        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": "pdf",
                "doc_role": ROLE_KNOWLEDGE,
                "page_count": len(pages),
                "word_count": word_count,
                "pages": pages
            }
        }

    @staticmethod
    def _heading_level(paragraph) -> int:
        """Heading depth for a paragraph, or 0 when it isn't a heading."""
        style = paragraph.style
        if style is None:
            return 0
        name = style.name or ""
        if name.startswith("Heading "):
            suffix = name[len("Heading "):].strip()
            if suffix.isdigit():
                return int(suffix)
        match = re.match(r'^Heading(\d)$', style.style_id or "")
        return int(match.group(1)) if match else 0

    @staticmethod
    def _parse_docx(filepath: str, filename: str) -> Dict[str, Any]:
        """Split a .docx at its headings so every chunk knows where it sits.

        The previous behaviour flattened the whole file into one string, which
        threw away the only structure these documents have. A chunk from
        "Create Order > Search Panel > Trip Type" is far more useful when the
        generator can ask for that heading by name instead of hoping cosine
        similarity lands on it.

        Tables are read in document order via iter_inner_content(), so each one
        stays inside the section it belongs to. The SCUI manual keeps its user
        roles, environment URLs and validation rules in tables; those were
        invisible to retrieval entirely, and collecting them separately at the
        end left them labelled "Table 10" with no way to tell which section
        they documented.
        """
        doc = docx.Document(filepath)
        sections: List[Dict[str, Any]] = []
        heading_stack: List[str] = []
        current: Dict[str, Any] = {"path": [], "lines": []}

        def flush():
            body = "\n".join(ln for ln in current["lines"] if ln.strip())
            if not body.strip():
                return
            path = " > ".join(current["path"]) if current["path"] else "Document body"
            sections.append({
                "page_num": len(sections) + 1,
                # The heading path leads the text so the embedding carries the
                # section's identity, not just its wording.
                "text": f"{path}\n\n{body}" if current["path"] else body,
                "extra": {"heading_path": path, "doc_role": ROLE_KNOWLEDGE},
            })

        for block in doc.iter_inner_content():
            if isinstance(block, Table):
                rows = [
                    " | ".join(cell.text.strip() for cell in row.cells)
                    for row in block.rows
                ]
                rows = [r for r in rows if r.replace("|", "").strip()]
                if rows:
                    current["lines"].append("\n".join(rows))
                continue

            para = block
            text = para.text.strip()
            level = DocumentParser._heading_level(para)
            if level:
                if not text:
                    continue
                flush()
                heading_stack = heading_stack[:level - 1]
                while len(heading_stack) < level - 1:
                    heading_stack.append("")
                heading_stack.append(text)
                current = {"path": [h for h in heading_stack if h], "lines": []}
            elif text:
                current["lines"].append(text)
        flush()

        if not sections:  # a file with no headings at all
            body = "\n".join(p.text for p in doc.paragraphs)
            sections = [{
                "page_num": 1,
                "text": body,
                "extra": {"heading_path": "Document body", "doc_role": ROLE_KNOWLEDGE},
            }]

        text_content = "\n".join(s["text"] for s in sections)

        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": "docx",
                "doc_role": ROLE_KNOWLEDGE,
                "page_count": len(sections),
                "word_count": len(text_content.split()),
                "pages": sections,
            }
        }

    @staticmethod
    def _parse_xlsx(filepath: str, filename: str) -> Dict[str, Any]:
        """Read the consolidated user-story workbook.

        Rows are pre-chunked rather than token-split: a user story is already
        the right size, and splitting one would separate its acceptance
        criteria from the behaviour they constrain. See backlog_parser.py.
        """
        register = parse_backlog(filepath)
        chunks = register_to_chunks(register)
        text_content = "\n\n".join(c["text"] for c in chunks)

        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": "xlsx",
                "doc_role": "backlog",
                "page_count": 1,
                "word_count": len(text_content.split()),
                "pages": [{"page_num": 1, "text": text_content}],
                # Honoured by Chunker.chunk_document — these bypass the token
                # chunker and are indexed exactly as built.
                "prechunked": chunks,
                "feature_count": len(register["features"]),
                "story_count": len(register["stories"]),
            }
        }

    @staticmethod
    def _parse_txt(filepath: str, filename: str) -> Dict[str, Any]:
        with open(filepath, 'r', encoding='utf-8') as f:
            text_content = f.read()

        word_count = len(text_content.split())
        file_type = "markdown" if filename.endswith('.md') else "txt"

        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": file_type,
                "doc_role": ROLE_KNOWLEDGE,
                "page_count": 1,
                "word_count": word_count,
                "pages": [{"page_num": 1, "text": text_content}]
            }
        }
