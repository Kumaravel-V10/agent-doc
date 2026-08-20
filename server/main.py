"""
RAG Agent Tool — FastAPI Server
Main entry point with REST API, WebSocket streaming, and static file serving.
"""

from fastapi import FastAPI, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import os
import re
import sys
import uuid
import json
import base64
import asyncio

# Windows' console defaults to a legacy codepage (cp1252) that can't encode
# many characters real documents contain (curly quotes, emoji in headings,
# etc.) -- without this, any print()/log call touching that content crashes
# the request instead of just being a log line.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
from datetime import datetime
from dotenv import load_dotenv
import tempfile
import docx
from docx.shared import Inches
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi import BackgroundTasks

from .engine.document_parser import DocumentParser
from .engine.chunker import Chunker
from .engine.embedding_engine import EmbeddingEngine
from .engine.vector_store import VectorStore
from .engine.bm25_search import BM25Search
from .engine.retriever import Retriever
from .engine.generator import Generator
from .engine.agent_orchestrator import AgentOrchestrator
from .data.document_store import DocumentStore
from .data.conversation_store import ConversationStore
from .engine.image_extractor import extract_images_from_docx
from .engine.docx_walker import walk_docx_sections
from .engine.docx_builder import build_docx_from_sections
from .engine.context_builder import retrieve_business_context
from .engine import (
    agent_loop, backlog_parser, browser_agent, browser_runtime,
    mission_brief, workflow_runner,
)
from .engine.ui_evidence import UIEvidenceStore
from playwright.async_api import async_playwright

load_dotenv()

app = FastAPI(
    title="RAG Agent Tool",
    description="Document Intelligence Platform with Retrieval-Augmented Generation",
    version="1.0.0",
)

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Initialize Engine Components ──────────────────────────────────────────────

# The engine singletons live in server/deps.py so the API and the upload worker
# share one Qdrant lock holder and one BM25 index — see that module for what
# went wrong when each built its own.
from .deps import (
    DATA_DIR, UPLOAD_DIR, DOCS_DIR, PUBLIC_DIR,
    vector_store, bm25_search, retriever, generator, orchestrator,
    doc_store, conv_store, chunker,
)


# ── Startup ──────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup_event():
    """Load persisted vector index on startup."""
    print(f"[OK] Loaded vector store: {vector_store.count()} vectors")
    print(f"[OK] Browser runtime: {browser_runtime.describe()}")

    # BM25 has no on-disk persistence of its own -- rehydrate it from the chunks
    # already indexed in Qdrant so hybrid search still has its keyword half after
    # a restart. Exactly once: this ran twice, double-weighting every term.
    try:
        chunks = [p["payload"] for p in vector_store.scroll_all()]
        if chunks:
            bm25_search.add_documents(chunks)
            print(f"[OK] Rehydrated BM25 index with {len(chunks)} chunks.")
    except Exception as e:
        print(f"[WARNING] Could not rehydrate BM25 index: {e}")


# ── Request Models ────────────────────────────────────────────────────────────

class SearchRequest(BaseModel):
    query: str
    mode: str = "hybrid"
    top_k: int = 5


class ChatRequest(BaseModel):
    message: str
    doc_ids: Optional[List[str]] = None
    conversation_id: Optional[str] = None


class CrawlTestData(BaseModel):
    """Known-good values the navigation agent must use when filling the
    search form. Without real values the search returns nothing, and every
    downstream screen (passenger details, seats, payment) stays disabled and
    uncapturable — see server/engine/workflow_runner.py."""
    origin: str = ""
    destination: str = ""
    depart_day: str = ""
    depart_month: str = ""
    depart_year: str = ""
    return_day: str = ""
    return_month: str = ""
    return_year: str = ""
    passengers: str = "1"
    trip_type: str = "Round Trip"


class CrawlConfig(BaseModel):
    app_url: str
    login_name: str = "QA Tester"
    login_email: str = "qa.tester@example.com"
    login_office: str = "TEST01"
    test_data: Optional[CrawlTestData] = None


class ConvertRequest(BaseModel):
    content: str
    topic: str
    style: str


@app.post("/api/convert/docx")
async def convert_to_docx(req: ConvertRequest):
    """Convert pre-generated markdown content to a DOCX file."""
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="Topic cannot be empty")

    # The MULTIPASS_STYLES is a set, so check membership
    label = req.style.title() 
    if req.style in {"manual", "release_notes"}:
        label = "Role-based Manual" if req.style == "manual" else "Release Notes"
        
    temp_path = _render_markdown_to_docx(req.content, f"{label}: {req.topic}", set())
    return FileResponse(
        temp_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"Generated_{label.replace(' ', '_')}_{req.topic.replace(' ', '_')[:20]}.docx",
        background=BackgroundTask(os.remove, temp_path)
    )


class GenerateRequest(BaseModel):
    topic: str
    doc_ids: Optional[List[str]] = None
    style: str = "summary"
    format: str = "markdown"
    persona: Optional[str] = None
    crawl: Optional[CrawlConfig] = None


# ── Document Endpoints ────────────────────────────────────────────────────────

@app.post("/api/upload")
@limiter.limit("5/minute")
async def upload_document(request: Request, background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """Upload and process a document in the background."""
    from .worker import process_document_task

    doc_id = str(uuid.uuid4())
    safe_filename = file.filename.replace(" ", "_")
    filepath = os.path.join(UPLOAD_DIR, f"{doc_id}_{safe_filename}")

    content = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)

    meta = {
        "id": doc_id,
        "filename": file.filename,
        "upload_date": datetime.utcnow().isoformat(),
        "status": "pending",
    }
    doc_store.add(meta)

    background_tasks.add_task(process_document_task, {}, filepath, file.filename, doc_id)

    return JSONResponse(content={
        "status": "pending",
        "id": doc_id,
        "message": "Document queued for processing.",
    })


@app.get("/api/documents")
async def list_documents():
    """List all uploaded documents."""
    docs = doc_store.list_all()
    return {"documents": docs}

@app.get("/api/documents/{doc_id}/status")
async def get_document_status(doc_id: str):
    """Get the processing status of a document."""
    doc = doc_store.get(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"id": doc_id, "status": doc.get("status", "unknown")}


@app.get("/api/documents/{doc_id}")
async def get_document(doc_id: str):
    """Get a specific document's metadata."""
    doc = doc_store.get(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str):
    """Delete a document and its metadata."""
    success = doc_store.delete(doc_id)
    if not success:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "success", "message": "Document deleted"}


# ── Feature register ──────────────────────────────────────────────────────────
#
# The consolidated user-story workbook is the scope authority for a release
# note: it says which features shipped in Drop 1, which are deferred, and which
# are internal-only. The UI renders this as the feature checklist, so the
# release-note scope comes from the customer's own backlog rather than from a
# model's guess about what was delivered.

_feature_register_cache: Dict[str, Any] = {}


def _load_feature_register() -> Dict[str, Any]:
    """Parse the backlog workbook from docs/, memoised on file mtime."""
    candidates = [
        os.path.join(DOCS_DIR, f)
        for f in (os.listdir(DOCS_DIR) if os.path.isdir(DOCS_DIR) else [])
        if f.lower().endswith((".xlsx", ".xlsm")) and not f.startswith("~$")
    ]
    if not candidates:
        raise HTTPException(
            status_code=404,
            detail="No feature workbook found in docs/ — the release-note scope comes from it.",
        )
    path = max(candidates, key=os.path.getmtime)
    stamp = os.path.getmtime(path)

    if _feature_register_cache.get("path") == path and _feature_register_cache.get("stamp") == stamp:
        return _feature_register_cache["register"]

    register = backlog_parser.parse_backlog(path)
    _feature_register_cache.update({"path": path, "stamp": stamp, "register": register})
    return register


@app.get("/api/features")
async def list_features(in_scope_only: bool = False):
    """The feature register behind release-note scoping."""
    try:
        register = _load_feature_register()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read the feature workbook: {e}")

    features = register["features"]
    if in_scope_only:
        features = [f for f in features if f["in_scope"]]

    return {
        "features": features,
        "config_items": [item["name"] for item in register["config_items"]],
        "airlines": register["airlines"],
        "source_file": register["source_file"],
        "story_count": len(register["stories"]),
    }


@app.get("/api/features/{feature_id}")
async def get_feature(feature_id: str, include_backlog: bool = False):
    """One feature with the stories and acceptance criteria backing it."""
    register = _load_feature_register()
    feature = backlog_parser.find_feature(register, feature_id)
    if not feature:
        raise HTTPException(status_code=404, detail=f"Feature {feature_id} is not in the register")
    return {
        "feature": feature,
        "stories": backlog_parser.stories_for_feature(register, feature_id, include_backlog),
        "acceptance_criteria": backlog_parser.acceptance_criteria_for_feature(register, feature_id),
    }


# ── Search Endpoint ───────────────────────────────────────────────────────────

@app.post("/api/search")
async def search(req: SearchRequest):
    """Semantic / keyword / hybrid search over indexed documents."""
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    results = retriever.retrieve(req.query, req.top_k, req.mode)
    return {"results": results, "query": req.query, "mode": req.mode}


# ── Chat Endpoint ─────────────────────────────────────────────────────────────

@app.post("/api/chat")
@limiter.limit("20/minute")
async def chat(request: Request, req: ChatRequest):
    """Chat with your documents using RAG (agentic pipeline)."""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    conv_id = req.conversation_id or str(uuid.uuid4())
    conv = conv_store.get(conv_id)

    if not conv:
        conv = {
            "id": conv_id,
            "title": req.message[:60],
            "messages": [],
            "doc_ids": req.doc_ids or [],
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
        }
        conv_store.add(conv)

    # Build conversation history for context
    history = [{"role": m["role"], "content": m["content"]} for m in conv["messages"][-10:]]

    # Run the agentic RAG pipeline
    try:
        result = await orchestrator.process_query(req.message, req.doc_ids, history)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")

    # Build citations for frontend
    citations = []
    for chunk_ref in result.get("citations", []):
        if isinstance(chunk_ref, dict):
            citations.append(chunk_ref)
        elif isinstance(chunk_ref, str):
            citations.append({"chunk_id": chunk_ref, "text": "", "source": "document", "page": 1})

    # Save messages to conversation
    conv["messages"].append({
        "role": "user",
        "content": req.message,
        "timestamp": datetime.utcnow().isoformat(),
    })
    conv["messages"].append({
        "role": "assistant",
        "content": result["response"],
        "citations": citations,
        "timestamp": datetime.utcnow().isoformat(),
    })
    conv["updated_at"] = datetime.utcnow().isoformat()
    conv_store.update(conv_id, conv)

    return {
        "response": result["response"],
        "conversation_id": conv_id,
        "citations": citations,
        "reasoning_steps": result.get("reasoning_steps", []),
        "retrieval_stats": result.get("retrieval_stats", {}),
    }


# ── Document Generation Endpoint ─────────────────────────────────────────────

def _chunk_source_file(chunk: Dict[str, Any]) -> Optional[str]:
    return chunk.get("source_file", chunk.get("chunk", {}).get("source_file"))


# Sentinel for an intentional page break (e.g. between top-level sections of a
# generated manual). Plain "---"/"***" lines are ordinary markdown horizontal
# rules and must NOT trigger a page break -- generated front matter and the
# multi-pass assembly use them as plain visual dividers, and eating them into
# a page break fragmented every document into one page per subsection.
PAGE_BREAK_MARKER = "<!-- pagebreak -->"


def _add_horizontal_rule(doc):
    """Render a markdown '---'/'***' line as an actual thin rule, not a page break."""
    p = doc.add_paragraph()
    p_pr = p._p.get_or_add_pPr()
    p_bdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), '6')
    bottom.set(qn('w:space'), '1')
    bottom.set(qn('w:color'), 'auto')
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def _render_markdown_to_docx(content: str, heading: str, cited_sources: set) -> str:
    """Convert generated markdown into a .docx file on disk and return its temp path.
    `cited_sources` (source filenames) scopes the appendix images to only the docs actually cited."""
    doc = docx.Document()
    doc.add_heading(heading, 0)

    lines = content.split('\n')
    in_table = False
    table_rows = []

    def render_table(rows, doc_obj):
        if not rows: return
        col_count = max(len(row) for row in rows)
        table = doc_obj.add_table(rows=len(rows), cols=col_count)
        table.style = 'Table Grid'
        for r_idx, row_data in enumerate(rows):
            for c_idx, cell_data in enumerate(row_data):
                table.cell(r_idx, c_idx).text = cell_data.strip()

    ordered_list_re = re.compile(r'^(\d+)\.\s+(.*)$')

    for line in lines:
        line = line.strip()
        if line.startswith('|') and line.endswith('|'):
            if re.match(r'^\|[\s:|-]+\|$', line):
                continue
            cells = [c.strip() for c in line.strip('|').split('|')]
            table_rows.append(cells)
            in_table = True
            continue
        else:
            if in_table:
                render_table(table_rows, doc)
                table_rows = []
                in_table = False

        if line == PAGE_BREAK_MARKER:
            doc.add_page_break()
            continue

        if line == '---' or line == '***':
            _add_horizontal_rule(doc)
            continue

        ordered_match = ordered_list_re.match(line)
        if line.startswith('# '):
            doc.add_heading(line[2:].replace('**', ''), level=1)
        elif line.startswith('## '):
            doc.add_heading(line[3:].replace('**', ''), level=2)
        elif line.startswith('### '):
            doc.add_heading(line[4:].replace('**', ''), level=3)
        elif line.startswith('#### '):
            doc.add_heading(line[5:].replace('**', ''), level=4)
        elif line.startswith('- ') or line.startswith('* '):
            p = doc.add_paragraph(style='List Bullet')
            text = line[2:]
            parts = text.split('**')
            for i, part in enumerate(parts):
                if i % 2 == 1:
                    p.add_run(part).bold = True
                else:
                    p.add_run(part)
        elif ordered_match:
            p = doc.add_paragraph(style='List Number')
            text = ordered_match.group(2)
            parts = text.split('**')
            for i, part in enumerate(parts):
                if i % 2 == 1:
                    p.add_run(part).bold = True
                else:
                    p.add_run(part)
        elif line == '':
            continue
        else:
            p = doc.add_paragraph()
            parts = line.split('**')
            for i, part in enumerate(parts):
                if i % 2 == 1:
                    p.add_run(part).bold = True
                else:
                    p.add_run(part)

    if in_table:
        render_table(table_rows, doc)

    # Only pull images from the .docx files that actually contributed source
    # chunks to this document — not every file in docs/ and uploads/.
    def _matches_cited_source(fname: str) -> bool:
        fname_lower = fname.lower()
        for src in cited_sources:
            src_lower = src.lower()
            src_normalized = src_lower.replace(" ", "_")
            if fname_lower == src_lower or fname_lower == src_normalized or fname_lower.endswith("_" + src_normalized):
                return True
        return False

    all_images = []
    for d_dir in [DOCS_DIR, UPLOAD_DIR]:
        if os.path.exists(d_dir):
            for fname in os.listdir(d_dir):
                if fname.lower().endswith('.docx') and _matches_cited_source(fname):
                    fpath = os.path.join(d_dir, fname)
                    extracted = extract_images_from_docx(fpath)
                    all_images.extend(extracted)

    if all_images:
        doc.add_heading("Appendix: Source Images", level=1)
        for img in all_images:
            try:
                doc.add_picture(img["path"], width=Inches(6))
            except Exception:
                pass

    fd, temp_path = tempfile.mkstemp(suffix=".docx")
    os.close(fd)
    doc.save(temp_path)
    return temp_path


def _resolve_document_path(doc_id: str, filename: str) -> Optional[str]:
    """Resolve a stored document's on-disk path. Uploads are saved as
    '{doc_id}_{safe_filename}' (see /api/upload); bulk-imported docs (docs/)
    keep their original filename."""
    if filename:
        upload_candidate = os.path.join(UPLOAD_DIR, f"{doc_id}_{filename.replace(' ', '_')}")
        if os.path.exists(upload_candidate):
            return upload_candidate
        docs_candidate = os.path.join(DOCS_DIR, filename)
        if os.path.exists(docs_candidate):
            return docs_candidate
    return None


def _resolve_document_path_by_filename(filename: str) -> Optional[str]:
    """Same idea as _resolve_document_path, but for chat -- retrieved chunks
    only carry a source filename, not the doc_id needed to look up an
    upload's on-disk '{doc_id}_{safe_filename}' path directly."""
    if not filename:
        return None
    docs_candidate = os.path.join(DOCS_DIR, filename)
    if os.path.exists(docs_candidate):
        return docs_candidate
    if os.path.exists(UPLOAD_DIR):
        safe = filename.replace(" ", "_")
        for fname in os.listdir(UPLOAD_DIR):
            if fname == filename or fname.endswith("_" + safe):
                return os.path.join(UPLOAD_DIR, fname)
    return None


def _find_chat_answer_images(chunks: List[Dict[str, Any]], query: str, max_images: int = 2) -> List[Dict[str, str]]:
    """
    Find screenshots to show alongside a chat answer: walk the top retrieved
    chunk's source .docx (server/engine/docx_walker.py, already built for the
    source-faithful generation pipeline) and pick the section whose heading/
    body best matches the query, returning its images as data URIs. Returns
    [] on anything unexpected -- images are a supplement to the text answer,
    never a reason to fail the chat response.
    """
    if not chunks:
        return []
    try:
        top_chunk = chunks[0]
        source_file = _chunk_source_file(top_chunk)
        if not source_file or not source_file.lower().endswith(".docx"):
            return []

        filepath = _resolve_document_path_by_filename(source_file)
        if not filepath:
            return []

        sections = walk_docx_sections(filepath)
        if not sections:
            return []

        query_words = set(re.findall(r'\w+', query.lower()))
        chunk_text = (top_chunk.get("text", top_chunk.get("chunk", {}).get("text", "")) or "").lower()

        best_section, best_score = None, 0
        for section in sections:
            images = [b for b in section["blocks"] if b["type"] == "image"]
            if not images:
                continue
            heading_words = set(re.findall(r'\w+', section["heading"].lower()))
            score = len(query_words & heading_words) * 3
            section_text = " ".join(b["text"] for b in section["blocks"] if b["type"] == "paragraph").lower()
            if chunk_text[:80] and chunk_text[:80] in section_text:
                score += 5
            if score > best_score:
                best_score, best_section = score, section

        if not best_section or best_score == 0:
            return []

        results = []
        for block in best_section["blocks"]:
            if block["type"] != "image" or len(results) >= max_images:
                continue
            if not os.path.exists(block["path"]):
                continue
            with open(block["path"], "rb") as f:
                data = base64.b64encode(f.read()).decode("ascii")
            results.append({"caption": best_section["heading"], "data_url": f"data:image/png;base64,{data}"})
        return results
    except Exception:
        return []


async def _adapt_parent_document(doc_id: str, topic: str, persona: Optional[str]):
    """Walk a parent .docx's real structure and adapt its sections for a persona.
    Returns (adapted_sections, kept_original_sections, doc_meta,
    documentation_gaps, business_sources) -- the two section lists are
    parallel (same length/order), as build_docx_from_sections and
    _adapted_sections_to_markdown expect.

    Each section is also enriched with separate business-knowledge context
    (server/engine/context_builder.py) from the rest of the knowledge base
    (excluding this document itself) -- the section's own text remains the
    UI evidence and always wins; anything from that context not reflected
    in the section becomes a documentation_gaps entry instead of being
    fabricated into the manual (see generator.py's adapt_section_for_persona).
    business_sources is the set of filenames that context actually came
    from, for citing alongside the UI-evidence source."""
    doc_meta = doc_store.get(doc_id)
    if not doc_meta:
        raise HTTPException(status_code=404, detail="Base document not found")

    filepath = _resolve_document_path(doc_id, doc_meta.get("filename", ""))
    if not filepath or not filepath.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Base document must be an available .docx file")

    all_sections = walk_docx_sections(filepath)
    if not all_sections:
        raise HTTPException(status_code=422, detail="Could not read any sections from the base document")

    kept_sections = await generator.triage_sections_for_persona(all_sections, persona)
    base_filename = doc_meta.get("filename", "")

    adapted_sections = []
    documentation_gaps = []
    business_sources = set()
    for section in kept_sections:
        rag_context = retrieve_business_context(section, persona, retriever, exclude_source=base_filename)
        business_sources.update(c["source_file"] for c in rag_context if c.get("source_file"))
        try:
            adapted = await generator.adapt_section_for_persona(section, topic, persona, rag_context)
        except Exception:
            # Keep the section rather than dropping it if adaptation fails --
            # fall back to its own original paragraph/subheading text.
            adapted = {
                "heading": section["heading"],
                "blocks": [b for b in section["blocks"] if b["type"] in ("paragraph", "subheading")],
            }
        for gap in adapted.get("documentation_gaps", []) or []:
            documentation_gaps.append(f"{adapted.get('heading', section['heading'])}: {gap}")
        adapted_sections.append(adapted)

    return adapted_sections, kept_sections, doc_meta, documentation_gaps, business_sources


async def _generate_from_live_app(
    doc_id: str,
    crawl: CrawlConfig,
    topic: str,
    persona: Optional[str],
    run_id: Optional[str] = None,
    on_event=None,
    headless: bool = False,
):
    """
    Walk the live application through its documented workflow in ONE forward
    pass (server/engine/workflow_runner.py), capturing a fresh screenshot per
    step, then adapt each step for the persona.

    Returns (adapted_sections, synthetic_original_sections, doc_meta,
    documentation_gaps, business_sources) in the same shape
    _adapt_parent_document() does, so build_docx_from_sections() and
    _adapted_sections_to_markdown() need no changes to consume either.

    The parent document supplies the step order (it already lists the
    workflow in document order); the live screenshots supply the UI
    evidence; server/engine/context_builder.py supplies separate business
    knowledge. The screenshot always wins on "what exists" -- anything the
    business context claims but the screen doesn't show becomes a
    documentation_gaps entry rather than being fabricated.
    """
    doc_meta = doc_store.get(doc_id)
    if not doc_meta:
        raise HTTPException(status_code=404, detail="Base document not found")

    filepath = _resolve_document_path(doc_id, doc_meta.get("filename", ""))
    if not filepath or not filepath.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Base document must be an available .docx file")

    all_sections = walk_docx_sections(filepath)
    if not all_sections:
        raise HTTPException(status_code=422, detail="Could not read any sections from the base document")

    async def emit(event):
        if on_event:
            await on_event(event)

    await emit({"type": "log", "message": "Selecting relevant sections for this persona…"})
    kept_sections = await generator.triage_sections_for_persona(all_sections, persona)
    base_filename = doc_meta.get("filename", "")
    total = len(kept_sections)

    # Not every documented section is a screen (front matter, glossaries,
    # appendices...). Identifying those up front stops the agent wasting a
    # full action budget hunting for screens that don't exist.
    is_ui_section = await generator.classify_ui_sections(kept_sections)
    ui_count = sum(1 for x in is_ui_section if x)
    print(f"[live-crawl] {total} sections kept for persona={persona!r} (of {len(all_sections)}); {ui_count} are real screens")
    await emit({
        "type": "log",
        "message": f"{total} of {len(all_sections)} sections selected — {ui_count} are application screens to capture. Opening the application…",
    })

    evidence = UIEvidenceStore(DATA_DIR, run_id or doc_id)
    test_data = crawl.test_data.dict() if crawl.test_data else {}
    evidence.start_run(crawl.app_url, persona, test_data, [s.get("heading", "") for s in kept_sections])

    # The browser half runs through browser_runtime so it lands on a loop that
    # can spawn a subprocess — under `uvicorn --reload` on Windows this one
    # cannot. `walk_on_event` is whatever that runtime hands back: the original
    # callback when running inline, a thread-bridged one when offloaded.
    async def _walk_live(on_event=None):
        async def walk_emit(event):
            if on_event:
                await on_event(event)

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=headless)
            page = await browser.new_page()
            try:
                await page.goto(crawl.app_url, wait_until="domcontentloaded", timeout=30000)
                await browser_agent.settle(page)
                login_result = await browser_agent.login(
                    page, crawl.login_name, crawl.login_email, crawl.login_office
                )
                if not login_result["ok"]:
                    await walk_emit({"type": "log", "message": f"Login problem: {login_result['error']}"})
                else:
                    await walk_emit({"type": "log", "message": "Signed in. Walking the workflow…"})

                results = await workflow_runner.run_workflow(
                    page=page,
                    app_url=crawl.app_url,
                    sections=kept_sections,
                    generator=generator,
                    persona=persona,
                    test_data=test_data,
                    evidence_store=evidence,
                    on_event=on_event,
                    is_ui_section=is_ui_section,
                )
                evidence.finish_run("completed")
                return results
            except Exception as e:
                evidence.finish_run("failed", str(e))
                raise
            finally:
                await browser.close()

    walk_results = await browser_runtime.run_browser_task(_walk_live, on_event=on_event)

    reached = sum(1 for r in walk_results if r["reached"])
    print(f"[live-crawl] captured {reached}/{total} steps live")
    await emit({
        "type": "log",
        "message": f"Captured {reached} of {total} steps from the live app. Writing the manual…",
    })

    adapted_sections = []
    synthetic_original_sections = []
    documentation_gaps = []
    business_sources = set()

    for i, result in enumerate(walk_results):
        section = result["section"]
        screenshot_path = result["screenshot_path"]

        await emit({
            "type": "log",
            "message": f"Writing section {i + 1}/{total}: {section.get('heading', '')}",
        })

        rag_context = retrieve_business_context(section, persona, retriever, exclude_source=base_filename)
        business_sources.update(c["source_file"] for c in rag_context if c.get("source_file"))
        try:
            adapted = await generator.adapt_section_from_screenshot(
                section, screenshot_path, persona, topic, rag_context
            )
        except Exception:
            adapted = {
                "heading": section["heading"],
                "blocks": [b for b in section["blocks"] if b["type"] in ("paragraph", "subheading")],
            }
        for gap in adapted.get("documentation_gaps", []) or []:
            documentation_gaps.append(f"{adapted.get('heading', section['heading'])}: {gap}")

        if screenshot_path:
            synthetic_original = {"level": section["level"], "blocks": [{"type": "image", "path": screenshot_path}]}
        else:
            # Step wasn't reachable live -- fall back to the reference doc's
            # own screenshot(s) rather than shipping a section with no image.
            synthetic_original = {
                "level": section["level"],
                "blocks": [b for b in section["blocks"] if b["type"] == "image"],
            }

        adapted_sections.append(adapted)
        synthetic_original_sections.append(synthetic_original)

    return adapted_sections, synthetic_original_sections, doc_meta, documentation_gaps, business_sources


def _adapted_sections_to_markdown(
    topic: str,
    persona: Optional[str],
    adapted_sections: List[Dict[str, Any]],
    original_sections: List[Dict[str, Any]],
    documentation_gaps: Optional[List[str]] = None,
) -> str:
    """Render adapted sections to markdown for the on-screen preview only --
    the actual .docx download is built natively by build_docx_from_sections,
    this never round-trips through this markdown form."""
    lines = [f"# {topic}"]
    if persona:
        lines.append(f"*Prepared for: {persona}*")

    for adapted, original in zip(adapted_sections, original_sections):
        level = max(1, min(4, original.get("level", 2)))
        lines.append("")
        lines.append(f"{'#' * (level + 1)} {adapted.get('heading', '')}")
        for block in adapted.get("blocks", []):
            btype = block.get("type")
            text = (block.get("text") or "").strip()
            if btype == "paragraph" and text:
                lines.append(text)
            elif btype == "bullet" and text:
                lines.append(f"- {text}")
            elif btype == "numbered" and text:
                lines.append(f"1. {text}")
            elif btype == "subheading" and text:
                try:
                    sub_level = int(block.get("level", level + 2))
                except (TypeError, ValueError):
                    sub_level = level + 2
                lines.append(f"{'#' * min(sub_level + 1, 6)} {text}")
            elif btype == "image":
                caption = block.get("caption", "")
                lines.append(f"*[Image: {caption}]*" if caption else "*[Image]*")

    if documentation_gaps:
        lines.append("")
        lines.append("## ⚠️ Documentation Gaps")
        lines.append(
            "The knowledge base describes the following, but they weren't reflected in the "
            "application evidence used to generate this document:"
        )
        for gap in documentation_gaps:
            lines.append(f"- {gap}")

    return "\n\n".join(lines)


def _build_evidence_citations(ui_source: str, business_sources) -> List[Dict[str, Any]]:
    """Citations distinguishing the UI-evidence source (base document or live
    app URL) from each business-knowledge source actually retrieved by
    server/engine/context_builder.py -- see the plan's evidence-separation
    rule: these are always kept as distinct entries, never merged."""
    citations = [{"type": "ui_evidence", "source": ui_source, "page": 1, "text": ""}]
    citations.extend(
        {"type": "business_rule", "source": src, "page": 1, "text": ""}
        for src in sorted(business_sources or [])
    )
    return citations


MULTIPASS_STYLES = {"manual": "Manual", "release_notes": "Release Notes"}


# ── Live manual generation: job registry + SSE ───────────────────────────────
#
# A live walkthrough takes minutes, so it can't be a single blocking request
# if the UI is to show progress. This is deliberately in-process (asyncio
# task + in-memory registry) rather than a broker: the earlier Redis/ARQ
# dependency was removed on purpose, and this is a locally-run tool. The
# trade-off is that in-flight runs are lost if the server restarts.

_manual_jobs: Dict[str, Dict[str, Any]] = {}


def _new_manual_job(req: "ManualRunRequest") -> str:
    run_id = str(uuid.uuid4())
    _manual_jobs[run_id] = {
        "id": run_id,
        "status": "pending",
        "topic": req.topic,
        "persona": req.persona,
        "style": req.style,
        # A single append-only event log is both the live feed and the replay
        # buffer. An earlier version kept a separate Queue alongside it, which
        # delivered every event twice: once from the replay pass, then again
        # from the queue that still held it.
        "events": [],
        "notify": asyncio.Event(),
        "content": None,
        "citations": [],
        "documentation_gaps": [],
        "sections": None,
        "originals": None,
        "error": "",
        "created_at": datetime.utcnow().isoformat(),
    }
    return run_id


async def _emit_job_event(run_id: str, event: Dict[str, Any]):
    job = _manual_jobs.get(run_id)
    if not job:
        return
    job["events"].append(event)
    job["notify"].set()


async def _run_manual_job(run_id: str, req: "ManualRunRequest"):
    job = _manual_jobs[run_id]
    job["status"] = "running"
    try:
        adapted, originals, doc_meta, gaps, business_sources = await _generate_from_live_app(
            req.doc_ids[0],
            req.crawl,
            req.topic,
            req.persona,
            run_id=run_id,
            on_event=lambda e: _emit_job_event(run_id, e),
            headless=req.headless,
        )
        job["content"] = _adapted_sections_to_markdown(req.topic, req.persona, adapted, originals, gaps)
        job["citations"] = _build_evidence_citations(req.crawl.app_url, business_sources)
        job["documentation_gaps"] = gaps
        job["sections"] = adapted
        job["originals"] = originals
        job["status"] = "done"
        await _emit_job_event(run_id, {"type": "done", "documentation_gaps": gaps})
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        await _emit_job_event(run_id, {"type": "error", "message": str(e)})
    finally:
        # Wake any open stream so it re-checks status and closes.
        job["notify"].set()


class ManualRunRequest(BaseModel):
    topic: str
    doc_ids: List[str]
    crawl: CrawlConfig
    style: str = "manual"
    persona: Optional[str] = None
    headless: bool = False


@app.post("/api/manual/start")
async def start_manual_run(req: ManualRunRequest):
    """Kick off a live-application walkthrough. Returns immediately with a
    run_id; watch progress on /api/manual/{run_id}/stream."""
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="Topic cannot be empty")
    if not req.doc_ids:
        raise HTTPException(
            status_code=400,
            detail="A base document is required — it supplies the workflow step order.",
        )
    if req.style not in MULTIPASS_STYLES:
        raise HTTPException(status_code=400, detail=f"style must be one of {list(MULTIPASS_STYLES)}")

    run_id = _new_manual_job(req)
    asyncio.create_task(_run_manual_job(run_id, req))
    return {"run_id": run_id, "status": "pending"}


# ── Goal-driven agent runs ───────────────────────────────────────────────────
#
# The walkthrough above needs a base document to supply its step order. This
# one needs only a persona and a use case: server/engine/mission_brief.py
# turns those into a milestone plan plus the business rules retrieved from the
# knowledge base, and server/engine/agent_loop.py works out the route through
# the application itself. Its output is workflow.json -- evidence a manual is
# generated from, rather than a manual directly.


class AgentRunRequest(BaseModel):
    use_case: str
    crawl: CrawlConfig
    persona: Optional[str] = None
    topic: str = ""
    max_steps: int = 60
    headless: bool = False
    # Off by default: the agent will genuinely reach a Pay button on a booking
    # flow, and that must be an explicit decision about a disposable
    # environment rather than a side effect of running the tool.
    allow_destructive: bool = False


def _new_agent_job(req: AgentRunRequest) -> str:
    run_id = str(uuid.uuid4())
    _manual_jobs[run_id] = {
        "id": run_id,
        "status": "pending",
        "topic": req.topic or req.use_case,
        "persona": req.persona,
        "style": "manual",
        "use_case": req.use_case,
        "events": [],
        "notify": asyncio.Event(),
        "content": None,
        "citations": [],
        "documentation_gaps": [],
        "sections": None,
        "originals": None,
        "workflow": None,
        "error": "",
        "created_at": datetime.utcnow().isoformat(),
    }
    return run_id


async def _run_agent_job(run_id: str, req: AgentRunRequest):
    job = _manual_jobs[run_id]
    job["status"] = "running"

    async def emit(event):
        await _emit_job_event(run_id, event)

    try:
        await emit({"type": "log", "message": "Planning the run from the knowledge base…"})
        brief = await mission_brief.build_mission_brief(
            req.persona, req.use_case, req.crawl.app_url, retriever, generator
        )
        if brief.get("degraded"):
            await emit({
                "type": "log",
                "message": "No knowledge base material matched this task — running without business context.",
            })
        brief_text = mission_brief.render_for_prompt(brief)

        evidence = UIEvidenceStore(DATA_DIR, run_id)
        test_data = req.crawl.test_data.dict() if req.crawl.test_data else {}
        evidence.start_agent_run(req.crawl.app_url, req.persona, req.use_case, brief, test_data)

        # Runs through browser_runtime so Playwright gets a subprocess-capable
        # event loop even under `uvicorn --reload` on Windows.
        async def _drive_agent(on_event=None):
            async def agent_emit(event):
                if on_event:
                    await on_event(event)

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=req.headless)
                page = await browser.new_page()
                try:
                    await page.goto(req.crawl.app_url, wait_until="domcontentloaded", timeout=30000)
                    await browser_agent.settle(page)

                    # A known sign-in form is cheaper and more reliable done
                    # directly than discovered by a vision model. If it fails the
                    # agent still sees the login screen and can work it out --
                    # that is the fallback, not an error.
                    if req.crawl.login_name:
                        login_result = await browser_agent.login(
                            page, req.crawl.login_name, req.crawl.login_email, req.crawl.login_office
                        )
                        if not login_result["ok"]:
                            await agent_emit({
                                "type": "log",
                                "message": f"Automatic sign-in didn't apply ({login_result['error']}) — "
                                           f"the agent will handle it.",
                            })

                    outcome = await agent_loop.run_agent_workflow(
                        page=page,
                        app_url=req.crawl.app_url,
                        use_case=req.use_case,
                        brief=brief,
                        brief_text=brief_text,
                        generator=generator,
                        evidence_store=evidence,
                        persona=req.persona,
                        test_data=test_data,
                        on_event=agent_emit,
                        max_steps=req.max_steps,
                        allow_destructive=req.allow_destructive,
                    )
                    evidence.finish_agent_run(
                        outcome["outcome"], outcome["reason"], outcome["milestones"], outcome["step_count"]
                    )
                    return outcome
                except Exception:
                    evidence.finish_agent_run("error", "run raised", [])
                    raise
                finally:
                    await browser.close()

        result = await browser_runtime.run_browser_task(_drive_agent, on_event=emit)

        job["workflow"] = {
            "run_id": run_id,
            "persona": req.persona,
            "use_case": req.use_case,
            "app_url": req.crawl.app_url,
            "brief": brief,
            **result,
        }
        job["status"] = "done"
        await emit({
            "type": "done",
            "outcome": result["outcome"],
            "reason": result["reason"],
            "captured": result["captured"],
            "documentation_gaps": [],
        })
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)
        await emit({"type": "error", "message": str(e)})
    finally:
        job["notify"].set()


@app.post("/api/agent/start")
async def start_agent_run(req: AgentRunRequest):
    """Kick off a goal-driven walkthrough. Returns a run_id immediately;
    progress streams on /api/manual/{run_id}/stream and the evidence lands on
    /api/agent/{run_id}/workflow."""
    if not req.use_case.strip():
        raise HTTPException(status_code=400, detail="A use case is required — it's what the agent works toward")
    if not req.crawl.app_url.strip():
        raise HTTPException(status_code=400, detail="An application URL is required")
    if not 1 <= req.max_steps <= 200:
        raise HTTPException(status_code=400, detail="max_steps must be between 1 and 200")

    run_id = _new_agent_job(req)
    asyncio.create_task(_run_agent_job(run_id, req))
    return {"run_id": run_id, "status": "pending"}


@app.get("/api/agent/{run_id}/workflow")
async def agent_run_workflow(run_id: str):
    """The captured evidence: milestones, per-screen steps, actions, outcome."""
    job = _manual_jobs.get(run_id)
    if not job:
        raise HTTPException(status_code=404, detail="Run not found")
    if job["status"] != "done":
        raise HTTPException(status_code=409, detail=f"Run is {job['status']}, not done")
    return job["workflow"]


@app.get("/api/manual/{run_id}/stream")
async def stream_manual_run(run_id: str):
    """Server-sent events for a run: step_start / step_done / log / done / error."""
    job = _manual_jobs.get(run_id)
    if not job:
        raise HTTPException(status_code=404, detail="Run not found")

    async def event_source():
        # Walk the shared event log by index: this replays everything that
        # already happened (so a page refresh mid-run isn't confusing) and
        # then follows along live, with no chance of double-delivery.
        idx = 0
        while True:
            while idx < len(job["events"]):
                yield f"data: {json.dumps(job['events'][idx])}\n\n"
                idx += 1
            if job["status"] in ("done", "failed"):
                break
            job["notify"].clear()
            try:
                await asyncio.wait_for(job["notify"].wait(), timeout=30)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/manual/{run_id}/status")
async def manual_run_status(run_id: str):
    job = _manual_jobs.get(run_id)
    if not job:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        "id": run_id,
        "status": job["status"],
        "error": job["error"],
        "documentation_gaps": job["documentation_gaps"],
    }


@app.get("/api/manual/{run_id}/result")
async def manual_run_result(run_id: str):
    job = _manual_jobs.get(run_id)
    if not job:
        raise HTTPException(status_code=404, detail="Run not found")
    if job["status"] != "done":
        raise HTTPException(status_code=409, detail=f"Run is {job['status']}, not done")
    if job.get("content") is None:
        # A goal-driven run's artifact is evidence, not prose -- manual
        # generation from workflow.json is a separate step.
        raise HTTPException(
            status_code=409,
            detail="This run produced workflow evidence, not a manual. See /api/agent/{run_id}/workflow.",
        )
    return {
        "content": job["content"],
        "title": f"{MULTIPASS_STYLES.get(job['style'], 'Manual')}: {job['topic']}",
        "citations": job["citations"],
        "documentation_gaps": job["documentation_gaps"],
        "style": job["style"],
        "format": "markdown",
    }


@app.get("/api/manual/{run_id}/docx")
async def manual_run_docx(run_id: str):
    job = _manual_jobs.get(run_id)
    if not job:
        raise HTTPException(status_code=404, detail="Run not found")
    if job["status"] != "done":
        raise HTTPException(status_code=409, detail=f"Run is {job['status']}, not done")
    if not job.get("sections"):
        raise HTTPException(
            status_code=409,
            detail="This run produced workflow evidence, not a manual. See /api/agent/{run_id}/workflow.",
        )

    label = MULTIPASS_STYLES.get(job["style"], "Manual")
    temp_path = build_docx_from_sections(
        f"{label}: {job['topic']}",
        job["persona"],
        job["sections"],
        job["originals"],
        job["documentation_gaps"],
    )
    return FileResponse(
        temp_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"Generated_{label.replace(' ', '_')}_{job['topic'].replace(' ', '_')[:20]}.docx",
        background=BackgroundTask(os.remove, temp_path),
    )


@app.post("/api/generate")
async def generate_doc(req: GenerateRequest):
    """Generate a new document from your knowledge base.

    "manual" and "release_notes" styles run a multi-pass pipeline (an
    outline call, then one generation call per item) synchronously in this
    request — it takes noticeably longer than the other styles' single
    completion. Passing a doc_ids[0] switches to the source-faithful path:
    that document's real sections/tables/images are walked and adapted for
    the persona instead of being synthesized from scattered RAG chunks.
    """
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="Topic cannot be empty")

    if req.style in MULTIPASS_STYLES and req.doc_ids and req.crawl:
        adapted_sections, kept_sections, doc_meta, documentation_gaps, business_sources = await _generate_from_live_app(
            req.doc_ids[0], req.crawl, req.topic, req.persona
        )
        content = _adapted_sections_to_markdown(req.topic, req.persona, adapted_sections, kept_sections, documentation_gaps)
        return {
            "content": content,
            "title": f"{MULTIPASS_STYLES[req.style]}: {req.topic}",
            "citations": _build_evidence_citations(req.crawl.app_url, business_sources),
            "documentation_gaps": documentation_gaps,
            "style": req.style,
            "format": req.format,
        }

    if req.style in MULTIPASS_STYLES and req.doc_ids:
        adapted_sections, kept_sections, doc_meta, documentation_gaps, business_sources = await _adapt_parent_document(
            req.doc_ids[0], req.topic, req.persona
        )
        content = _adapted_sections_to_markdown(req.topic, req.persona, adapted_sections, kept_sections, documentation_gaps)
        return {
            "content": content,
            "title": f"{MULTIPASS_STYLES[req.style]}: {req.topic}",
            "citations": _build_evidence_citations(doc_meta.get("filename", ""), business_sources),
            "documentation_gaps": documentation_gaps,
            "style": req.style,
            "format": req.format,
        }

    if req.style in MULTIPASS_STYLES:
        try:
            result = await generator.generate_document_multipass(
                req.topic, req.persona, retriever, doc_type=req.style
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")
        return {
            "content": result["content"],
            "title": f"{MULTIPASS_STYLES[req.style]}: {req.topic}",
            "citations": result["citations"],
            "style": req.style,
            "format": req.format,
        }

    # Retrieve relevant context
    chunks = retriever.retrieve(req.topic, 15, "hybrid")

    try:
        content = await generator.generate_document(
            req.topic, chunks, req.style, req.format, req.persona
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")

    # Build citations
    citations = []
    for c in chunks[:10]:
        citations.append({
            "source": c.get("source_file", c.get("chunk", {}).get("source_file", "unknown")),
            "page": c.get("page_num", c.get("chunk", {}).get("page_num", 1)),
            "text": (c.get("text", c.get("chunk", {}).get("text", "")))[:150],
        })

    return {
        "content": content,
        "title": f"{req.style.title()}: {req.topic}",
        "citations": citations,
        "style": req.style,
        "format": req.format,
    }


@app.post("/api/generate/docx")
async def generate_docx(req: GenerateRequest):
    """Generate a new document and return it as a DOCX file."""
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="Topic cannot be empty")

    if req.style in MULTIPASS_STYLES and req.doc_ids and req.crawl:
        adapted_sections, kept_sections, doc_meta, documentation_gaps, business_sources = await _generate_from_live_app(
            req.doc_ids[0], req.crawl, req.topic, req.persona
        )
        label = MULTIPASS_STYLES[req.style]
        temp_path = build_docx_from_sections(
            f"{label}: {req.topic}", req.persona, adapted_sections, kept_sections, documentation_gaps
        )
        return FileResponse(
            temp_path,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=f"Generated_{label.replace(' ', '_')}_{req.topic.replace(' ', '_')[:20]}.docx",
            background=BackgroundTask(os.remove, temp_path)
        )

    if req.style in MULTIPASS_STYLES and req.doc_ids:
        adapted_sections, kept_sections, doc_meta, documentation_gaps, business_sources = await _adapt_parent_document(
            req.doc_ids[0], req.topic, req.persona
        )
        label = MULTIPASS_STYLES[req.style]
        temp_path = build_docx_from_sections(
            f"{label}: {req.topic}", req.persona, adapted_sections, kept_sections, documentation_gaps
        )
        return FileResponse(
            temp_path,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=f"Generated_{label.replace(' ', '_')}_{req.topic.replace(' ', '_')[:20]}.docx",
            background=BackgroundTask(os.remove, temp_path)
        )

    if req.style in MULTIPASS_STYLES:
        try:
            result = await generator.generate_document_multipass(
                req.topic, req.persona, retriever, doc_type=req.style
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")
        content = result["content"]
        label = MULTIPASS_STYLES[req.style]
        cited_sources = {c.get("source") for c in result["citations"] if c.get("source")}
        temp_path = _render_markdown_to_docx(content, f"{label}: {req.topic}", cited_sources)
        return FileResponse(
            temp_path,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=f"Generated_{label.replace(' ', '_')}_{req.topic.replace(' ', '_')[:20]}.docx",
            background=BackgroundTask(os.remove, temp_path)
        )

    chunks = retriever.retrieve(req.topic, 15, "hybrid")

    try:
        content = await generator.generate_document(
            req.topic, chunks, req.style, req.format, req.persona
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")

    cited_sources = {src for src in (_chunk_source_file(c) for c in chunks) if src}
    temp_path = _render_markdown_to_docx(content, f"{req.style.title()}: {req.topic}", cited_sources)

    return FileResponse(
        temp_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"Generated_Document_{req.topic.replace(' ', '_')[:20]}.docx",
        background=BackgroundTask(os.remove, temp_path)
    )



# ── Conversation Endpoints ───────────────────────────────────────────────────

@app.get("/api/conversations")
async def list_conversations():
    """List all chat conversations."""
    convs = conv_store.list_all()
    # Return lightweight list (without full message bodies)
    return {
        "conversations": [
            {
                "id": c["id"],
                "title": c.get("title", "Untitled"),
                "message_count": len(c.get("messages", [])),
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
            }
            for c in convs
        ]
    }


@app.get("/api/conversations/{conv_id}")
async def get_conversation(conv_id: str):
    """Get a conversation with all messages."""
    conv = conv_store.get(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(conv_id: str):
    """Delete a conversation."""
    success = conv_store.delete(conv_id)
    if not success:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"status": "success", "message": "Conversation deleted"}


# ── Stats Endpoint ────────────────────────────────────────────────────────────

@app.get("/api/stats")
async def get_stats():
    """Get system statistics."""
    docs = doc_store.list_all()
    convs = conv_store.list_all()
    total_chunks = sum(d.get("chunk_count", 0) for d in docs)
    total_words = sum(d.get("word_count", 0) for d in docs)

    return {
        "total_documents": len(docs),
        "total_chunks": total_chunks,
        "total_words": total_words,
        "total_conversations": len(convs),
        "vector_count": vector_store.count(),
        "documents": len(docs),
        "vectors": vector_store.count(),
        "conversations": len(convs),
    }


# ── WebSocket for Streaming Chat ─────────────────────────────────────────────

@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """WebSocket endpoint for streaming chat responses."""
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            query = data.get("message", data.get("query", ""))
            doc_ids = data.get("doc_ids", [])
            conversation_id = data.get("conversation_id")

            if not query.strip():
                await websocket.send_json({"type": "error", "data": "Empty query"})
                continue

            # Retrieve context
            chunks = retriever.retrieve(query, 5, "hybrid")

            # Stream response
            full_response = ""
            try:
                async for token in generator.stream_response(query, chunks):
                    full_response += token
                    await websocket.send_json({"type": "chunk", "data": token})

                # Build citations
                citations = [
                    {
                        "source": c.get("source_file", c.get("chunk", {}).get("source_file", "unknown")),
                        "page": c.get("page_num", c.get("chunk", {}).get("page_num", 1)),
                        "text": (c.get("text", c.get("chunk", {}).get("text", "")))[:100],
                    }
                    for c in chunks[:5]
                ]

                # Save to conversation if we have an ID
                if conversation_id:
                    conv = conv_store.get(conversation_id)
                    if conv:
                        conv["messages"].append({"role": "user", "content": query, "timestamp": datetime.utcnow().isoformat()})
                        conv["messages"].append({"role": "assistant", "content": full_response, "citations": citations, "timestamp": datetime.utcnow().isoformat()})
                        conv_store.update(conversation_id, conv)

                images = _find_chat_answer_images(chunks, query)

                await websocket.send_json({
                    "type": "done",
                    "data": full_response,
                    "citations": citations,
                    "images": images,
                    "conversation_id": conversation_id,
                })

            except Exception as e:
                await websocket.send_json({"type": "error", "data": str(e)})

    except WebSocketDisconnect:
        pass
    except Exception:
        pass


# ── Static Files (Frontend) ──────────────────────────────────────────────────
# Mount MUST be last — it acts as a catch-all

@app.get("/api/test_pipeline")
async def test_pipeline():
    try:
        from fastapi.testclient import TestClient
        client = TestClient(app)
        with open("test_doc.txt", "w") as f:
            f.write("Space is vast and largely empty. The solar system contains eight planets.\n")
        
        with open("test_doc.txt", "rb") as f:
            response = client.post("/api/upload", files={"file": f})
        
        return {"upload_status": response.status_code, "upload_resp": response.json()}
    except Exception as e:
        import traceback
        return {"error": str(e), "traceback": traceback.format_exc()}

app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="public")
