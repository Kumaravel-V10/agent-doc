"""
GPT-4o Generation Engine — RAG-powered response and document generation.

Features:
- Context-aware chat with proper RAG prompt engineering
- Document generation from retrieved sources
- Streaming responses via async generators
- Citation tracking
"""

import openai
import os
import json
import base64
from datetime import datetime
from typing import List, Dict, Any, AsyncGenerator, Optional

from . import model_router


class Generator:
    """
    LLM generation engine.
    Handles both conversational RAG and document generation.

    Every completion goes through model_router.complete(), which adapts the
    call to the target model family — see server/engine/model_router.py.
    """

    def __init__(self):
        self._client = None
        self._navigation_client = None
        self._writer_client = None
        self.model = model_router.general_model()
        # Browser navigation is the hardest reasoning job in this app (read a
        # screenshot + accessibility tree, pick the one right element), so it
        # can be pointed at a stronger model than everything else. Unset =>
        # same model/client as the rest, i.e. no behavior change.
        self.navigation_model = model_router.navigation_model()
        # Long-form prose. Unset => same as the general model.
        self.writer_model = model_router.writer_model()

    def _make_client(self):
        """Azure if configured, else direct OpenAI."""
        azure_key = os.getenv("AZURE_OPENAI_API_KEY")
        if azure_key:
            return openai.AsyncAzureOpenAI(
                api_key=azure_key,
                api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01"),
                azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
            )
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY or AZURE_OPENAI_API_KEY is not set. Please update your .env file."
            )
        return openai.AsyncOpenAI(api_key=api_key)

    @property
    def client(self):
        """Lazy initialization of OpenAI client — only created when first needed."""
        if self._client is None:
            self._client = self._make_client()
        return self._client

    @property
    def navigation_client(self):
        """Client used for navigation/vision calls.

        If NAVIGATION_MODEL names a model the Azure deployment doesn't serve
        (e.g. a direct-OpenAI gpt-5) and a plain OPENAI_API_KEY is present,
        route just those calls to OpenAI directly while everything else keeps
        using Azure. Otherwise this is the same client as `client`.
        """
        if self._navigation_client is None:
            direct_key = os.getenv("OPENAI_API_KEY")
            use_direct = bool(os.getenv("NAVIGATION_MODEL")) and bool(direct_key)
            self._navigation_client = openai.AsyncOpenAI(api_key=direct_key) if use_direct else self.client
        return self._navigation_client

    @property
    def writer_client(self):
        """Client used for long-form prose calls.

        Same escape hatch as `navigation_client`: if WRITER_MODEL names a model
        the Azure deployment doesn't serve, those calls go straight to OpenAI
        while retrieval and everything else stay on Azure.
        """
        if self._writer_client is None:
            direct_key = os.getenv("OPENAI_API_KEY")
            use_direct = bool(os.getenv("WRITER_MODEL")) and bool(direct_key)
            self._writer_client = openai.AsyncOpenAI(api_key=direct_key) if use_direct else self.client
        return self._writer_client

    def _build_context_prompt(self, context_chunks: List[Dict[str, Any]]) -> str:
        """Build a formatted context section from retrieved chunks."""
        if not context_chunks:
            return "No relevant documents found in the knowledge base."

        context_parts = []
        for i, chunk in enumerate(context_chunks):
            # Handle both flattened and nested chunk formats
            if "chunk" in chunk and isinstance(chunk["chunk"], dict):
                text = chunk["chunk"].get("text", "")
                source = chunk["chunk"].get("source_file", "unknown")
                page = chunk["chunk"].get("page_num", "?")
            else:
                text = chunk.get("text", "")
                source = chunk.get("source_file", "unknown")
                page = chunk.get("page_num", "?")

            if text.strip():
                score = chunk.get("score", 0)
                context_parts.append(
                    f"[Source {i + 1}] File: {source} | Page: {page} | Relevance: {score:.2f}\n{text}"
                )

        if not context_parts:
            return "No relevant content found in the knowledge base."

        return "Retrieved Context:\n\n" + "\n\n---\n\n".join(context_parts)

    async def generate_response(
        self,
        query: str,
        context_chunks: List[Dict[str, Any]],
        conversation_history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Generate a RAG-powered response to the user's query.
        
        Returns:
            { "content": str, "citations": list }
        """
        conversation_history = conversation_history or []

        system_prompt = (
            "You are an expert AI research assistant with deep knowledge in document analysis. "
            "You answer questions based STRICTLY on the provided context documents. "
            "\n\nIMPORTANT RULES:\n"
            "1. Base your answers ONLY on the provided context. Do not hallucinate or make up information.\n"
            "2. When citing information, reference the source using [Source N] format.\n"
            "3. If the context doesn't contain enough information to fully answer, say so clearly.\n"
            "4. Be thorough but concise. Use markdown formatting for readability.\n"
            "5. If multiple sources provide complementary information, synthesize them.\n"
            "6. Highlight key findings, data points, and conclusions.\n"
        )

        context_text = self._build_context_prompt(context_chunks)

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text}
        ]

        # Add conversation history (last 10 messages max)
        for msg in conversation_history[-10:]:
            messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append({"role": "user", "content": query})

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.3,
            max_tokens=2000,
        )

        response_text = response.choices[0].message.content

        # Extract citations from context chunks
        citations = []
        for i, chunk in enumerate(context_chunks[:10]):
            if "chunk" in chunk and isinstance(chunk["chunk"], dict):
                citations.append({
                    "index": i + 1,
                    "chunk_id": chunk["chunk"].get("chunk_id", ""),
                    "source": chunk["chunk"].get("source_file", "unknown"),
                    "page": chunk["chunk"].get("page_num", 1),
                    "text": chunk["chunk"].get("text", "")[:200],
                    "score": chunk.get("score", 0),
                })
            else:
                citations.append({
                    "index": i + 1,
                    "chunk_id": chunk.get("chunk_id", ""),
                    "source": chunk.get("source_file", "unknown"),
                    "page": chunk.get("page_num", 1),
                    "text": chunk.get("text", "")[:200],
                    "score": chunk.get("score", 0),
                })

        return {"content": response_text, "citations": citations}

    async def generate_document(
        self,
        topic: str,
        source_chunks: List[Dict[str, Any]],
        style: str = "summary",
        format: str = "markdown",
        persona: str = None,
    ) -> str:
        """
        Generate a new document synthesized from retrieved knowledge.
        
        Args:
            topic: The topic/title for the generated document
            source_chunks: Retrieved context chunks to base the document on
            style: One of "summary", "report", "analysis", "explanation", "tutorial", "manual"
            format: "markdown" or "plain"
            persona: Target audience persona (e.g., "Service Desk Agent", "Business User")
        """
        style_instructions = {
            "summary": (
                "Write a concise executive summary. Start with key takeaways, "
                "then provide a structured overview of the main points. "
                "Use bullet points for clarity."
            ),
            "report": (
                "Write a formal, detailed report with sections: "
                "Executive Summary, Introduction, Key Findings, Detailed Analysis, "
                "and Conclusion. Use professional language."
            ),
            "analysis": (
                "Write a thorough analytical document. Examine the subject from "
                "multiple angles, identify patterns, compare perspectives, "
                "and draw evidence-based conclusions."
            ),
            "explanation": (
                "Write a clear, educational explanation suitable for someone "
                "new to the topic. Use analogies, examples, and a logical "
                "progression from basic concepts to advanced details."
            ),
            "tutorial": (
                "Write a step-by-step tutorial or guide. Include prerequisites, "
                "detailed instructions, examples, tips, and common pitfalls. "
                "Make it actionable and practical."
            ),
        }

        format_instruction = (
            "Format the output in clean Markdown with headers, lists, and emphasis."
            if format == "markdown"
            else "Format the output as plain text with clear section breaks."
        )

        context_text = self._build_context_prompt(source_chunks)

        if style == "manual":
            # For manual style, use the dedicated manual prompt builder (built lazily —
            # only needed when this style is actually selected)
            system_prompt = self._build_manual_style_instruction(persona) + "\n\n" + format_instruction
            if persona:
                system_prompt += (
                    f"\n\nPERSONA INSTRUCTION:\n"
                    f"This manual is written specifically for the **{persona}** persona. "
                    f"Adapt ALL language, terminology, examples, workflows, and instructions "
                    f"to be immediately useful and understandable for a {persona}. "
                    f"Use the vocabulary and concepts that a {persona} would use daily. "
                    f"Frame every section from the perspective of a {persona}'s responsibilities "
                    f"and day-to-day tasks.\n"
                )
        else:
            style_instruction = style_instructions.get(style, f"Write a document following this specific style/role: {style}")
            system_prompt = (
                f"You are a professional document writer and knowledge synthesizer.\n\n"
                f"TASK: Generate a {style} document about: {topic}\n\n"
                f"STYLE INSTRUCTIONS: {style_instruction}\n\n"
                f"FORMAT: {format_instruction}\n\n"
                f"RULES:\n"
                f"1. Base the document STRICTLY on the provided source material.\n"
                f"2. Cite sources using [Source N] notation.\n"
                f"3. Synthesize information coherently — don't just list excerpts.\n"
                f"4. Include a title and clear section structure.\n"
                f"5. Make the document comprehensive but not repetitive.\n"
            )
            if persona:
                system_prompt += (
                    f"\nPERSONA INSTRUCTION:\n"
                    f"Tailor this document specifically for the following persona: {persona}. "
                    f"Focus on their specific workflows and use appropriate terminology.\n"
                )

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text},
            {"role": "user", "content": f"Generate the {style} document about: {topic}"},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.7,
            max_tokens=16384,
        )

        return response.choices[0].message.content

    def _build_manual_style_instruction(self, persona: str = None) -> str:
        """Build the detailed SCUI-style manual prompt template."""
        persona_label = persona if persona else "the target user"
        
        return f"""You are a professional technical writer. Generate a comprehensive User Manual document that follows this EXACT structure and format. Use the retrieved source material as the content basis.

DOCUMENT STRUCTURE — Follow this structure precisely, using numbered headings:

---

# [Product/Application Name]
## User Manual
**Date:** [Today's date]

---

## Document Release Note

| Field | Value |
|-------|-------|
| Customer | [Infer from source material] |
| Project | [Infer from source material] |

### Document Details

| Detail | Value |
|--------|-------|
| Document Title | [Product Name] User Manual |
| Version | 1.0 |
| Status | Draft |

### Revision Details

| Version | Date | Author | Description |
|---------|------|--------|-------------|
| 1.0 | [Today] | AI Generated | Initial version |

---

## About this Document

### Purpose
Write a clear purpose statement explaining what this manual covers and what the reader will learn. Example pattern: "This manual explains how to use [Application Name], and it consolidates functional and operational guidance required to efficiently [main purpose]."

### Intended Audience
This document is intended for:
- List each target audience role as a bullet point
- Include {persona_label} as the primary audience

### Authorized Use Permission
Include a standard confidentiality notice.

---

## Abbreviations

| Abbreviation | Full Form |
|-------------|-----------|
| [Abbr] | [Full form] |

(Include all relevant abbreviations found in the source material)

---

## Table of Contents
(List all numbered sections below)

---

## 1. Introduction

Write a clear introduction paragraph describing the application/system and its key capabilities. Then list the main capabilities as bullet points:
- Capability 1
- Capability 2
- etc.

End with a summary statement about the overall value.

### 1.1 Scope
"This document covers the end-to-end [workflow] including:"
- List each scope item as a bullet

### 1.2 User Roles and Access Rights
"This section describes the roles available and the access rights associated with each role."

| Role | Description | Access Rights |
|------|-------------|---------------|
| [Role 1] | [Description] | [Rights] |
| [Role 2] | [Description] | [Rights] |

---

## 2. Getting Started

### 2.1 How to Navigate to the Application
"You can access the application in the following ways, depending on your role and entry point."

#### 2.1.1 [Access Method 1]
Provide numbered step-by-step instructions:
1. Step one
2. Step two
3. Step three

#### 2.1.2 [Access Method 2]
Provide numbered step-by-step instructions.

#### 2.1.3 Logging Out
"To logout from the application, [instructions]."

---

## 3. [Primary Feature/Workflow]

### 3.1 Steps to [Primary Action]
"Follow these steps to [action] in the application:"
1. Step with cross-reference: "See Section 3.2 [Section Name]"
2. Step with cross-reference
3. Continue for all steps

### 3.2 [Sub-feature]
Detailed explanation with numbered steps where applicable.

### 3.3 [Sub-feature]
#### 3.3.1 [Detail]
Provide field-by-field or component-by-component details.

Continue with as many sub-sections (3.4, 3.5, 3.6...) as needed to cover all features found in the source material.

---

## 4. [Secondary Feature/Workflow] (if applicable)
Follow the same pattern of numbered headings and step-by-step instructions.

---

## 5. Important Notes
List critical validation rules, warnings, and best practices as bullet points.

---

FORMATTING RULES:
1. Use NUMBERED headings throughout (1., 1.1, 1.1.1, etc.) — this is mandatory.
2. Use **bold** for field names, button labels, and UI elements.
3. Use bullet lists (- ) for capabilities, scope items, and feature lists.
4. Use numbered lists (1. 2. 3.) for step-by-step instructions.
5. Use markdown tables for structured data (roles, abbreviations, environment URLs, details).
6. Include cross-references between sections using "See Section X.X [Name]" format.
7. Write in professional, clear, instructional language — as if writing an official product manual.
8. Base ALL content strictly on the provided source material. Do NOT invent features or workflows.
9. The document should be comprehensive — cover every feature and workflow found in the source material.
10. Do NOT use [Source N] citations in the manual body — this is a polished end-user document."""

    # ── Multi-pass document generation (manuals, release notes) ─────────
    #
    # A single completion (generate_document()) is capped by max_tokens and
    # by the handful of chunks passed in, so it can't reach the depth of a
    # real multi-chapter document. These methods instead plan a persona-scoped
    # outline from a broad retrieval, then expand each outline item with its
    # own focused retrieval + LLM call, so total depth scales with the number
    # of items instead of one completion's token ceiling.
    # generate_document_multipass() below dispatches between the "manual" and
    # "release_notes" method pairs and orchestrates the calls end to end,
    # running synchronously in the request handler.

    async def plan_manual_outline(
        self, topic: str, persona: Optional[str], retriever
    ) -> Dict[str, Any]:
        """
        Run a broad, diversified retrieval and ask the LLM to plan a
        persona-scoped manual outline (front matter + ordered sections)
        grounded in what's actually available, rather than a fixed skeleton.
        """
        queries = [
            topic,
            f"{topic} features and workflows",
            f"{topic} roles and permissions",
        ]
        seen_chunk_ids = set()
        context_chunks: List[Dict[str, Any]] = []
        for query in queries:
            for chunk in retriever.retrieve(query, 20, "hybrid"):
                chunk_id = chunk.get("chunk_id") or id(chunk)
                if chunk_id in seen_chunk_ids:
                    continue
                seen_chunk_ids.add(chunk_id)
                context_chunks.append(chunk)

        persona_label = persona if persona else "general users of the system"
        context_text = self._build_context_prompt(context_chunks)

        system_prompt = f"""You are a lead technical writer planning a user manual for the "{topic}" system, written specifically for the **{persona_label}** persona.

Using ONLY the retrieved source material below, decide what this manual should cover for that persona. Omit areas of the system the {persona_label} persona would not use in their day-to-day work, and order sections by how central they are to that persona's responsibilities. Produce between 3 and 8 top-level sections depending on how much relevant material is actually present — do not pad with sections the source material doesn't support.

Respond with STRICT JSON only, matching this exact shape:
{{
  "purpose": "one paragraph explaining what this manual covers and what the reader will learn",
  "audience": ["role or persona description", "..."],
  "scope": ["scope bullet", "..."],
  "abbreviations": [{{"abbr": "ABBR", "full_form": "Full Form"}}],
  "sections": [{{"number": 1, "title": "Section Title", "description": "one sentence describing what this section will cover"}}]
}}"""

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text},
            {"role": "user", "content": f"Plan the manual outline for: {topic}"},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.3,
            max_tokens=2000,
            response_format={"type": "json_object"},
        )

        outline = json.loads(response.choices[0].message.content)
        outline["context_chunks"] = context_chunks
        return outline

    async def expand_manual_section(
        self, section: Dict[str, Any], topic: str, persona: Optional[str], retriever
    ) -> Dict[str, Any]:
        """Generate one outline section's content, grounded in its own focused retrieval."""
        query = f"{section.get('title', '')} {topic}"
        chunks = retriever.retrieve(query, 12, "hybrid")
        context_text = self._build_context_prompt(chunks)

        persona_label = persona if persona else "the target user"
        number = section.get("number", "?")
        title = section.get("title", "Untitled Section")
        description = section.get("description", "")

        system_prompt = f"""You are a professional technical writer continuing work on a user manual for the "{topic}" system, written for the **{persona_label}** persona.

You are writing ONLY section {number}, titled "{title}". Section focus: {description}

FORMATTING RULES:
1. Start with the heading "## {number}. {title}" and use numbered sub-headings ({number}.1, {number}.1.1, etc.) as needed — this is mandatory.
2. Use **bold** for field names, button labels, and UI elements.
3. Use bullet lists (- ) for feature/capability lists, numbered lists (1. 2. 3.) for step-by-step instructions.
4. Use markdown tables for structured data (roles, fields, validation rules, etc.).
5. Adapt language, terminology, and examples for the {persona_label} persona's daily responsibilities.
6. Base ALL content strictly on the provided source material. Do NOT invent features or workflows.
7. Do NOT restate the manual title, do NOT write a table of contents, do NOT write any section other than {number}.
8. Do NOT use [Source N] citations in the body — this is a polished end-user document."""

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text},
            {"role": "user", "content": f"Write section {number}: {title}"},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.7,
            max_tokens=3000,
        )

        return {"content": response.choices[0].message.content, "chunks": chunks}

    def _build_manual_front_matter(
        self, topic: str, persona: Optional[str], outline: Dict[str, Any]
    ) -> str:
        """Render the manual's front matter from the outline's real (not placeholder) data."""
        persona_label = persona if persona else "the target user"
        audience = outline.get("audience") or [persona_label]
        scope = outline.get("scope") or []
        abbreviations = outline.get("abbreviations") or []
        sections = outline.get("sections") or []

        audience_lines = "\n".join(f"- {a}" for a in audience)
        scope_lines = "\n".join(f"- {s}" for s in scope)
        abbr_rows = "\n".join(f"| {a.get('abbr', '')} | {a.get('full_form', '')} |" for a in abbreviations)
        toc_lines = "\n".join(f"{s.get('number', i + 1)}. {s.get('title', '')}" for i, s in enumerate(sections))
        today = datetime.utcnow().strftime("%B %d, %Y")

        return f"""# {topic}
## User Manual
**Date:** {today}

---

## About this Document

### Purpose
{outline.get('purpose', '')}

### Intended Audience
This document is intended for:
{audience_lines}

### Scope
{scope_lines if scope_lines else '- ' + topic}

### Authorized Use Permission
This document is confidential and intended solely for the use of the individuals or organizations to whom it is addressed.

---

## Abbreviations

| Abbreviation | Full Form |
|-------------|-----------|
{abbr_rows if abbr_rows else "| - | - |"}

---

## Table of Contents
{toc_lines}
"""

    async def plan_release_notes_outline(
        self, topic: str, persona: Optional[str], retriever
    ) -> Dict[str, Any]:
        """
        Broad retrieval + one LLM call planning a release notes outline:
        purpose, terminology, a list of feature developments grouped by
        module, and any product fixes -- grounded in what's actually in
        the source material.
        """
        queries = [
            topic,
            f"{topic} new features and enhancements",
            f"{topic} bug fixes and known issues",
        ]
        seen_chunk_ids = set()
        context_chunks: List[Dict[str, Any]] = []
        for query in queries:
            for chunk in retriever.retrieve(query, 20, "hybrid"):
                chunk_id = chunk.get("chunk_id") or id(chunk)
                if chunk_id in seen_chunk_ids:
                    continue
                seen_chunk_ids.add(chunk_id)
                context_chunks.append(chunk)

        persona_label = persona if persona else "general users of the system"
        context_text = self._build_context_prompt(context_chunks)

        system_prompt = f"""You are a product manager writing release notes for the "{topic}" system, for the **{persona_label}** persona.

Using ONLY the retrieved source material below, identify every distinct feature, enhancement, or change described, and any product fixes. Group developments by the module/area they belong to. Do not invent features the source material doesn't support. Produce between 3 and 10 development items depending on how much relevant material is actually present.

Respond with STRICT JSON only, matching this exact shape:
{{
  "purpose": "one paragraph explaining what this release notes document announces",
  "terminology": [{{"term": "Term", "definition": "definition"}}],
  "developments": [{{"number": 1, "module": "Module name", "title": "Feature title", "type": "New feature|Enhancement|Configuration", "description": "one sentence summary"}}],
  "product_fixes": [{{"title": "short title", "description": "one sentence description"}}]
}}"""

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text},
            {"role": "user", "content": f"Plan the release notes outline for: {topic}"},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.3,
            max_tokens=2000,
            response_format={"type": "json_object"},
        )

        outline = json.loads(response.choices[0].message.content)
        outline["context_chunks"] = context_chunks
        return outline

    async def expand_release_notes_item(
        self, item: Dict[str, Any], topic: str, persona: Optional[str], retriever
    ) -> Dict[str, Any]:
        """Generate one development item's write-up: activation details, benefits, functional description."""
        query = f"{item.get('title', '')} {item.get('module', '')} {topic}"
        chunks = retriever.retrieve(query, 12, "hybrid")
        context_text = self._build_context_prompt(chunks)

        persona_label = persona if persona else "the target user"
        number = item.get("number", "?")
        title = item.get("title", "Untitled Feature")
        module = item.get("module", "")
        item_type = item.get("type", "Enhancement")
        description = item.get("description", "")

        system_prompt = f"""You are a product manager continuing work on release notes for the "{topic}" system, for the **{persona_label}** persona.

You are writing ONLY item {number}, "{title}" (module: {module}, type: {item_type}). Summary: {description}

FORMATTING RULES:
1. Start with the heading "### {number}. {title}" followed by a line "**Module:** {module} | **Type:** {item_type}".
2. Then a "#### Activation details" subsection: a small markdown table with columns "Type" and "Qualification" describing how this feature is activated/configured, based on the source material -- if the source material doesn't specify, write "Auto-activated" / "No configuration required".
3. Then a "#### Main benefits" subsection: 2-4 bullet points.
4. Then a "#### Functional description" subsection: 1-3 paragraphs explaining how it works, grounded strictly in the source material.
5. Adapt language for the {persona_label} persona.
6. Base ALL content strictly on the provided source material. Do NOT invent behavior.
7. Do NOT write any item other than {number}. Do NOT use [Source N] citations in the body."""

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text},
            {"role": "user", "content": f"Write item {number}: {title}"},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.7,
            max_tokens=1500,
        )

        return {"content": response.choices[0].message.content, "chunks": chunks}

    def _build_release_notes_front_matter(
        self, topic: str, persona: Optional[str], outline: Dict[str, Any]
    ) -> str:
        """Render the release notes' front matter: purpose, terminology, and a What's New summary table."""
        developments = outline.get("developments") or []
        product_fixes = outline.get("product_fixes") or []
        terminology = outline.get("terminology") or []

        terminology_rows = "\n".join(f"| {t.get('term', '')} | {t.get('definition', '')} |" for t in terminology)
        whats_new_rows = "\n".join(
            f"| {d.get('module', '')} | {d.get('title', '')} | {d.get('type', '')} |" for d in developments
        )
        today = datetime.utcnow().strftime("%B %d, %Y")

        if product_fixes:
            fixes_lines = "\n".join(f"- **{f.get('title', '')}:** {f.get('description', '')}" for f in product_fixes)
            fixes_section = f"\n\n## Product Fixes\n\n{fixes_lines}"
        else:
            fixes_section = "\n\n## Product Fixes\n\nNot applicable — no fixes in this release."

        return f"""# {topic}
## Release Notes
**Date:** {today}

---

## How to Read This Document

### Purpose
{outline.get('purpose', '')}

### Terminology

| Term | Definition |
|------|-----------|
{terminology_rows if terminology_rows else "| - | - |"}

---

## What's New

| Module | Feature | Type |
|--------|---------|------|
{whats_new_rows if whats_new_rows else "| - | - | - |"}
{fixes_section}

---

## New Developments
"""

    async def generate_document_multipass(
        self, topic: str, persona: Optional[str], retriever, doc_type: str = "manual"
    ) -> Dict[str, Any]:
        """
        Orchestrate a multi-pass document pipeline: plan a persona-scoped
        outline, expand each item with its own focused retrieval, then
        assemble into a single markdown document. Runs synchronously end to
        end (one outline call + one call per item), so callers should
        expect this to take noticeably longer than a single completion.

        doc_type: "manual" or "release_notes".
        Returns {"content": str, "citations": [...]}.
        """
        if doc_type == "release_notes":
            outline = await self.plan_release_notes_outline(topic, persona, retriever)
            items = outline.get("developments") or []
            if not items:
                raise RuntimeError("Could not plan a release notes outline from the available source material.")
            front_matter = self._build_release_notes_front_matter(topic, persona, outline)
            expand = self.expand_release_notes_item
        else:
            outline = await self.plan_manual_outline(topic, persona, retriever)
            items = outline.get("sections") or []
            if not items:
                raise RuntimeError("Could not plan a manual outline from the available source material.")
            front_matter = self._build_manual_front_matter(topic, persona, outline)
            expand = self.expand_manual_section

        all_chunks = list(outline.get("context_chunks") or [])
        body_parts = []

        for item in items:
            result = await expand(item, topic, persona, retriever)
            body_parts.append(result["content"])
            all_chunks.extend(result["chunks"])

        # A literal "---" is an ordinary markdown horizontal rule to the docx
        # renderer, not a page break (see server/main.py's PAGE_BREAK_MARKER) --
        # use the explicit marker here so each top-level item starts a fresh page.
        content = front_matter + "\n\n<!-- pagebreak -->\n\n" + "\n\n<!-- pagebreak -->\n\n".join(body_parts)

        citations = []
        seen = set()
        for c in all_chunks:
            src = c.get("source_file", c.get("chunk", {}).get("source_file", "unknown"))
            page = c.get("page_num", c.get("chunk", {}).get("page_num", 1))
            text = (c.get("text", c.get("chunk", {}).get("text", "")))[:150]
            key = (src, page, text)
            if key in seen:
                continue
            seen.add(key)
            citations.append({"source": src, "page": page, "text": text})

        return {"content": content, "citations": citations[:20]}

    # ── Parent-document-based generation (source-faithful, with inline images) ──
    #
    # generate_document_multipass() above synthesizes a NEW outline from
    # scattered RAG chunks. These methods instead take a single parent
    # document already walked into ordered sections by
    # server/engine/docx_walker.py (real headings, real body text, real
    # tables, real images in their original position) and adapt that
    # existing structure for a persona -- keeping images tied to the text
    # that explains them instead of dumping them in an end-of-document
    # appendix. Output is structured JSON, not markdown: the caller
    # (server/engine/docx_builder.py) builds the .docx natively instead of
    # regex-parsing LLM-authored markdown.

    def _serialize_section_for_prompt(self, section: Dict[str, Any]) -> tuple:
        """Render a docx_walker section back into readable text for the LLM,
        marking image positions as [IMAGE N] and summarizing tables as
        read-only context (tables are copied verbatim by the caller, never
        re-authored by the model). Returns (text, image_count)."""
        lines = []
        image_count = 0
        for block in section["blocks"]:
            if block["type"] == "paragraph":
                lines.append(block["text"])
            elif block["type"] == "subheading":
                lines.append(f"{'#' * block['level']} {block['text']}")
            elif block["type"] == "table":
                lines.append("[TABLE, for context only -- do not reproduce]")
                for row in block["rows"][:4]:
                    lines.append(" | ".join(row))
            elif block["type"] == "image":
                lines.append(f"[IMAGE {image_count}]")
                image_count += 1
        return "\n".join(lines), image_count

    async def triage_sections_for_persona(
        self, sections: List[Dict[str, Any]], persona: Optional[str]
    ) -> List[Dict[str, Any]]:
        """
        Given a parent document's real sections (in original document order),
        ask the LLM which ones a persona actually needs. Order is never
        changed -- this pipeline stays source-faithful, it only filters.
        """
        if not persona or not sections:
            return sections

        preview_lines = []
        for i, s in enumerate(sections):
            first_para = next((b["text"] for b in s["blocks"] if b["type"] == "paragraph"), "")
            preview_lines.append(f"{i}. [Level {s['level']}] {s['heading']} -- {first_para[:120]}")
        preview_text = "\n".join(preview_lines)

        system_prompt = f"""You are curating an existing manual for the **{persona}** persona by selecting which of its sections are relevant.

Below is the ordered list of sections in the source document (index, heading level, heading, preview). Level 1 headings are chapter titles; level 2 are topics within a chapter.

Return STRICT JSON: {{"keep_indices": [0, 2, 3, ...]}} -- the indices a {persona} needs, from the list below. Do not invent sections. Keep introduction/front-matter sections that give necessary context. Exclude sections about areas the persona wouldn't use day-to-day, unless the document is short enough that everything is relevant.

SECTIONS:
{preview_text}"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Select the sections relevant for a {persona}."},
        ]

        try:
            response = await model_router.complete(
                self.client,
                self.model,
                messages=messages,
                temperature=0.2,
                max_tokens=1000,
                response_format={"type": "json_object"},
            )
            result = json.loads(response.choices[0].message.content)
            keep = {i for i in result.get("keep_indices", []) if isinstance(i, int) and 0 <= i < len(sections)}
        except Exception:
            keep = set(range(len(sections)))

        if not keep:
            keep = set(range(len(sections)))

        # A kept level-2 section's most recent preceding level-1 chapter title
        # must survive too, so the chapter grouping isn't lost.
        for i in list(keep):
            if sections[i]["level"] >= 2:
                for j in range(i - 1, -1, -1):
                    if sections[j]["level"] == 1:
                        keep.add(j)
                        break

        return [sections[i] for i in sorted(keep)]

    async def classify_ui_sections(self, sections: List[Dict[str, Any]]) -> List[bool]:
        """
        Mark which sections actually describe a SCREEN in the application.

        A manual contains plenty of prose that has no UI behind it -- front
        matter, introductions, scope statements, glossaries, validation-rule
        tables, appendices. Sending a browser agent to "navigate to" those is
        not just wasteful (a full action budget of vision calls burned per
        section) but harmful: the exploratory clicking drifts the browser into
        an unexpected state that then breaks the steps which *are* real
        screens. One cheap call up front avoids all of it.

        Returns a parallel list of booleans; defaults to all-True if the call
        fails, preserving previous behavior rather than skipping everything.
        """
        if not sections:
            return []

        listing = []
        for i, s in enumerate(sections):
            first_para = next((b["text"] for b in s["blocks"] if b.get("type") == "paragraph"), "")
            has_images = any(b.get("type") == "image" for b in s["blocks"])
            listing.append(
                f"{i}. \"{s['heading']}\" (level {s['level']}, "
                f"{'has screenshots' if has_images else 'no screenshots'}) -- {first_para[:120]}"
            )

        system_prompt = f"""You are triaging a software user manual's sections before a browser agent walks the live application.

For each section below, decide whether it documents an actual SCREEN or interactive step in the application (something you could navigate to and screenshot), or whether it is pure documentation prose with no screen behind it.

Screens: login, search forms, results lists, detail pages, checkout/payment steps, configuration modules, dashboards.
NOT screens: front matter, purpose/scope/audience statements, introductions, glossaries and abbreviation lists, conventions, validation-rule reference tables, appendices, "important notes", end-to-end flow diagrams, narrative use-case walkthroughs.

A section that has screenshots in the source is usually (not always) a real screen.

Respond with STRICT JSON: {{"ui_indices": [0, 3, 4, ...]}} listing ONLY the indices that are real application screens.

SECTIONS:
{chr(10).join(listing)}"""

        try:
            response = await model_router.complete(
                self.client,
                self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Which sections are real application screens?"},
                ],
                temperature=0.1,
                max_tokens=800,
                response_format={"type": "json_object"},
            )
            result = json.loads(response.choices[0].message.content)
            ui = {i for i in result.get("ui_indices", []) if isinstance(i, int) and 0 <= i < len(sections)}
            if not ui:
                return [True] * len(sections)
            return [i in ui for i in range(len(sections))]
        except Exception:
            return [True] * len(sections)

    def _build_business_context_block(self, rag_context: Optional[List[Dict[str, Any]]]) -> str:
        """Render business-knowledge chunks (server/engine/context_builder.py)
        as labeled text, kept separate from UI evidence in the prompt."""
        if not rag_context:
            return ""
        lines = []
        for i, chunk in enumerate(rag_context):
            text = chunk.get("text", "")
            if not text:
                continue
            source = chunk.get("source_file", "unknown")
            lines.append(f"[Business Context {i + 1}] Source: {source}\n{text}")
        return "\n\n".join(lines)

    def _build_gap_instruction_section(self, business_context_block: str) -> str:
        """The prompt section enforcing 'UI evidence is ground truth, business
        context explains why but never asserts what exists' -- and turns any
        violation into a documentation_gaps entry instead of a fabricated step."""
        if not business_context_block:
            return ""
        return f"""
BUSINESS CONTEXT below is separate background (policy/process knowledge) -- use it ONLY to explain WHY a step matters or add relevant caveats. It must NEVER be used to assert that a feature, button, or field exists in the application -- the UI EVIDENCE is the only ground truth for what the app actually contains. If the business context describes a capability that ISN'T reflected in the UI evidence, do NOT depict it as existing -- instead add a one-sentence entry to a "documentation_gaps" list in your JSON output describing the mismatch.

BUSINESS CONTEXT:
{business_context_block}
"""

    async def adapt_section_for_persona(
        self,
        section: Dict[str, Any],
        topic: Optional[str],
        persona: Optional[str],
        rag_context: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Rewrite one parent-document section's real content for the given
        persona. Images are referenced by index into that section's own
        image list (server/engine/docx_builder.py resolves the index back to
        the real file) so captions land at the position the model chose,
        right next to the text that explains them.

        `rag_context` (server/engine/context_builder.py) is separate business
        knowledge -- it explains WHY, never asserts WHAT exists in the app.
        The section's own text is the UI evidence and always wins; anything
        from rag_context not reflected there becomes a documentation_gaps
        entry instead of being fabricated into the manual.
        """
        source_text, image_count = self._serialize_section_for_prompt(section)
        persona_label = persona if persona else "the target user"
        topic_line = f' for "{topic}"' if topic else ""
        business_context_block = self._build_business_context_block(rag_context)
        gap_instruction_section = self._build_gap_instruction_section(business_context_block)

        system_prompt = f"""You are adapting one section of an existing manual{topic_line} for the **{persona_label}** persona. Rewrite the language, examples, and framing to be immediately useful for a {persona_label}'s daily work -- simplify jargon, trim anything not relevant to that persona -- but do NOT invent facts, steps, or behavior that isn't in the source text below.

The source section contains {image_count} image(s), marked inline as [IMAGE 0], [IMAGE 1], etc. -- these are REAL screenshots from the original document. Weave a brief, natural reference to each into your adapted text at the point it's most relevant (e.g. "as shown below"), and emit it as an "image" block at that exact position with a one-sentence caption describing what it shows, based on the surrounding source text.
{gap_instruction_section}
Respond with STRICT JSON only, matching this shape:
{{
  "heading": "adapted section heading",
  "blocks": [
    {{"type": "paragraph", "text": "..."}},
    {{"type": "bullet", "text": "..."}},
    {{"type": "numbered", "text": "..."}},
    {{"type": "subheading", "level": 3, "text": "..."}},
    {{"type": "image", "index": 0, "caption": "one-sentence caption"}}
  ],
  "documentation_gaps": ["one-sentence mismatch between business context and UI evidence, if any"]
}}
Use "bullet"/"numbered" for list items (one block per item), "subheading" only for genuine internal sub-topics, and include exactly one "image" block per [IMAGE N] marker in the source, at the position that makes sense. Any [TABLE] shown is for context only -- do not reproduce table content, it is inserted automatically. Omit "documentation_gaps" or leave it an empty list if there are none.

UI EVIDENCE -- SOURCE SECTION (heading level {section['level']}: "{section['heading']}"):
{source_text}"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Adapt this section for a {persona_label}."},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.5,
            max_tokens=3000,
            response_format={"type": "json_object"},
        )

        adapted = json.loads(response.choices[0].message.content)
        adapted.setdefault("heading", section.get("heading", ""))
        adapted.setdefault("blocks", [])
        adapted.setdefault("documentation_gaps", [])
        return adapted

    # ── Live-application walkthrough (vision) ────────────────────────────
    #
    # Same idea as the parent-document pipeline above, but the "source"
    # is a live running app instead of a static file: server/engine/
    # browser_agent.py drives a real browser and server/engine/
    # workflow_runner.py walks it through the documented workflow. These two
    # methods do the vision-LLM parts of that loop -- deciding what to click
    # next, and describing what a fresh screenshot actually shows (catching
    # drift from the old static text).

    async def decide_navigation_action(
        self,
        step_goal: str,
        step_description: str,
        snapshot: Dict[str, Any],
        actions_so_far: List[Dict[str, Any]],
        persona: Optional[str],
        test_data: Optional[Dict[str, Any]] = None,
        completed_steps: Optional[List[str]] = None,
        next_step_goal: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        One step of the live-app navigation loop. The model picks an element
        by its `ref` (stamped into the DOM by browser_agent.snapshot), not by
        echoing back a text string -- so what it chooses is exactly what gets
        acted on. It also sees the accessibility tree and the real error text
        from any failed attempt, so it can actually adapt instead of
        repeating a losing move.
        """
        persona_label = persona if persona else "the target user"

        element_lines = []
        for e in snapshot.get("elements", []):
            bits = [f"{e['ref']}", f"[{e['role']}]", f'"{e.get("name", "")}"']
            if e.get("value"):
                bits.append(f"value={e['value']!r}")
            if not e.get("enabled", True):
                bits.append("DISABLED")
            element_lines.append("- " + " ".join(bits))
        elements_text = "\n".join(element_lines) or "(none detected)"

        actions_text = "\n".join(
            f"{i + 1}. {a.get('action')} {a.get('ref', '')} "
            f"{'OK' if a.get('ok') else 'FAILED: ' + str(a.get('error', ''))[:120]}"
            for i, a in enumerate(actions_so_far)
        ) or "(none yet)"

        test_data_text = ""
        if test_data:
            pairs = "\n".join(f"- {k}: {v}" for k, v in test_data.items() if v not in (None, ""))
            if pairs:
                test_data_text = (
                    "\nUse EXACTLY these values when filling the search/booking form -- they are known to "
                    f"return real results in this test environment:\n{pairs}\n"
                )

        progress_text = ""
        if completed_steps:
            progress_text = "\nSteps already captured in this walkthrough:\n" + "\n".join(
                f"- {s}" for s in completed_steps[-8:]
            ) + "\n"

        next_step_hint = (
            f'The next step in the manual is "{next_step_goal}" — leave the application in a state '
            f"where that becomes reachable."
            if next_step_goal else ""
        )

        system_prompt = f"""You are driving a real browser through a live web application to capture the "{step_goal}" screen for a user manual, for the **{persona_label}** persona.

What this step should show, according to the reference manual:
{step_description[:700]}
{progress_text}{test_data_text}
CURRENT SCREEN
url: {snapshot.get('url', '')}
title: {snapshot.get('title', '')}

Accessibility tree:
{snapshot.get('aria_tree', '(unavailable)')}

Interactive elements you can act on (address them by their ref):
{elements_text}

Attempts already made for THIS step (read the failure reasons and do something different):
{actions_text}

Decide the SINGLE next action. Respond with STRICT JSON:
{{"action": "click"|"fill"|"select"|"press"|"done"|"give_up", "ref": "ref_N (required except for done/give_up)", "value": "text to type, option label, or key to press", "reasoning": "one short sentence"}}

Rules:
- Address elements ONLY by the ref shown above. Never invent a ref.
- A DISABLED element cannot be acted on -- satisfy whatever enables it first (e.g. fill required fields before a disabled Search button becomes clickable).
- Multi-part date fields (DD / MMM / YYYY) must each be filled separately.
- This is a sequential application: you are WALKING THE WORKFLOW, not just sightseeing. If this step contains a form or an action that later steps depend on, actually complete it (fill it with the values above and submit) before answering "done". {next_step_hint}
- Answer "done" only when the CURRENT screen genuinely shows what this step describes AND you have carried out this step's action.
- Answer "give_up" only if this step is genuinely not reachable from here."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": "What should I do next?"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{snapshot.get('screenshot_b64', '')}"}},
            ]},
        ]

        try:
            response = await model_router.complete(
                self.navigation_client,
                self.navigation_model,
                messages=messages,
                temperature=0.2,
                max_tokens=400,
                response_format={"type": "json_object"},
            )
            decision = json.loads(response.choices[0].message.content)
            decision.setdefault("action", "give_up")
            decision.setdefault("ref", "")
            decision.setdefault("value", "")
            decision.setdefault("reasoning", "")
            return decision
        except Exception as e:
            return {
                "action": "give_up",
                "ref": "",
                "value": "",
                "reasoning": f"decision call failed: {str(e).strip().splitlines()[0][:120]}",
            }

    async def adapt_section_from_screenshot(
        self,
        section: Dict[str, Any],
        screenshot_path: Optional[str],
        persona: Optional[str],
        topic: Optional[str],
        rag_context: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        The vision equivalent of adapt_section_for_persona(): describes what's
        ACTUALLY visible in a fresh live screenshot (trusting it over the old
        reference text, which may be stale) instead of re-describing the
        reference doc blindly. Returns the same {heading, blocks: [...]}
        shape adapt_section_for_persona() does, so docx_builder.py needs no
        changes to consume either.

        `rag_context` is business knowledge, separate from what's on screen --
        see adapt_section_for_persona()'s docstring for the same UI-evidence-
        wins / documentation_gaps rule, which applies identically here with
        the live screenshot standing in as the UI evidence.
        """
        if not screenshot_path or not os.path.exists(screenshot_path):
            # No live screenshot available (section wasn't reachable) --
            # fall back to the ordinary text-only adaptation.
            return await self.adapt_section_for_persona(section, topic, persona, rag_context)

        persona_label = persona if persona else "the target user"
        topic_line = f' for "{topic}"' if topic else ""
        reference_text, _ = self._serialize_section_for_prompt(section)
        business_context_block = self._build_business_context_block(rag_context)
        gap_instruction_section = self._build_gap_instruction_section(business_context_block)

        with open(screenshot_path, "rb") as f:
            screenshot_b64 = base64.b64encode(f.read()).decode("ascii")

        system_prompt = f"""You are documenting a live application{topic_line} for the **{persona_label}** persona. You are given a FRESH screenshot of the "{section.get('heading', '')}" step, taken just now from the running application, plus the OLD reference text describing what this step used to look like:

{reference_text}

Describe what is ACTUALLY visible in the attached screenshot, adapted for a {persona_label}'s daily work. If the live screen differs from the old reference text, trust the SCREENSHOT -- the application may have changed since the reference was written. Do not invent fields or buttons that aren't visible.
{gap_instruction_section}
Respond with STRICT JSON only, matching this shape:
{{
  "heading": "adapted section heading",
  "blocks": [
    {{"type": "paragraph", "text": "..."}},
    {{"type": "bullet", "text": "..."}},
    {{"type": "numbered", "text": "..."}},
    {{"type": "image", "index": 0, "caption": "one-sentence caption describing the screenshot"}}
  ],
  "documentation_gaps": ["one-sentence mismatch between business context and what's visible on screen, if any"]
}}
Include exactly one "image" block (index 0, referring to the attached screenshot) at the position that makes sense in your explanation. Omit "documentation_gaps" or leave it an empty list if there are none."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": f"Describe this screen for a {persona_label}."},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}},
            ]},
        ]

        response = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.5,
            max_tokens=1500,
            response_format={"type": "json_object"},
        )

        adapted = json.loads(response.choices[0].message.content)
        adapted.setdefault("heading", section.get("heading", ""))
        adapted.setdefault("blocks", [])
        adapted.setdefault("documentation_gaps", [])
        return adapted

    # ── Goal-driven agent (persona + use case, no reference document) ─────
    #
    # The three calls below drive server/engine/agent_loop.py. They differ
    # from decide_navigation_action() above in two ways that matter:
    #
    #   1. The goal is a use case the user stated ("book a flight from
    #      Chennai to Singapore"), not a heading lifted from an existing
    #      manual -- so no reference document is required to run at all.
    #   2. Deciding and judging are SEPARATE calls. In the older loop the
    #      same call that chose the action also declared "done", and
    #      server/engine/screen_matcher.py exists specifically to clean up
    #      after that self-assessment being wrong. An actor grading its own
    #      work grades it generously; evaluate_goal_progress() is given the
    #      screen and the trail but no stake in the answer.

    async def build_mission_brief(
        self,
        persona: Optional[str],
        use_case: str,
        app_url: str,
        rag_context: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Plan a run before the browser opens: extract the business rules that
        should shape the agent's choices, and break the use case into coarse
        milestones.

        Called once per run by server/engine/mission_brief.py. The rules here
        are what let the agent honour something like "this persona travels
        economy" when picking between options on screen -- knowledge that in
        the document-driven pipeline arrived too late to affect anything.
        """
        persona_label = persona if persona else "the target user"
        business_context_block = self._build_business_context_block(rag_context)
        context_section = (
            f"\nKNOWLEDGE BASE EXTRACTS (the organisation's own policies, processes and terminology):\n"
            f"{business_context_block}\n"
            if business_context_block else
            "\n(No knowledge base material was found for this task -- plan from the use case alone "
            "and leave 'rules' empty rather than inventing policy.)\n"
        )

        system_prompt = f"""You are briefing an autonomous browser agent before it walks a live web application at {app_url} to carry out a real task, so that its run can be turned into a user manual.

PERSONA: {persona_label}
TASK: {use_case}
{context_section}
Produce the agent's brief. Two jobs:

1. Business context — pull out ONLY what would change a decision the agent makes on screen: rules and constraints it must honour (e.g. which fare class or approval this persona requires), domain terminology it will encounter, and prerequisites that must hold before starting. Every rule must come from the extracts above; if the extracts say nothing relevant, return an empty list. Never invent policy.

2. Milestones — break the task into 5-10 coarse checkpoints in the order they will most likely occur, each with a one-line observable success signal ("a list of matching flights is displayed"). These are a PLAN, not a script: the agent may complete them out of order, and the application is the final authority. Cover the whole task through to its confirmation/completion screen. Include signing in as the first milestone only if the application is likely to require it.

Respond with STRICT JSON only:
{{
  "summary": "two sentences: what the agent is trying to achieve, and for whom",
  "rules": ["constraint that should influence a choice on screen"],
  "terminology": ["term — short definition"],
  "prerequisites": ["something that must be true before starting"],
  "milestones": [{{"name": "short checkpoint name", "success_signal": "what is visibly true when this is done"}}]
}}"""

        response = await model_router.complete(
            self.client,
            self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Brief the agent for: {use_case}"},
            ],
            temperature=0.3,
            max_tokens=1500,
            response_format={"type": "json_object"},
        )

        brief = json.loads(response.choices[0].message.content)
        brief.setdefault("summary", use_case)
        for key in ("rules", "terminology", "prerequisites", "milestones"):
            if not isinstance(brief.get(key), list):
                brief[key] = []

        clean_milestones = []
        for m in brief["milestones"]:
            if isinstance(m, dict) and m.get("name"):
                clean_milestones.append({
                    "name": str(m["name"])[:80],
                    "success_signal": str(m.get("success_signal", ""))[:200],
                })
            elif isinstance(m, str) and m.strip():
                clean_milestones.append({"name": m[:80], "success_signal": ""})
        brief["milestones"] = clean_milestones
        return brief

    def _render_history(self, history: List[Dict[str, Any]], limit: int = 12) -> str:
        """The recent action trail, named by what was on screen rather than by
        ref. 'fill "From" = Chennai' is something the model can reason about;
        'fill ref_37' is not -- refs are re-stamped on every snapshot, so a
        ref from six steps ago refers to nothing."""
        if not history:
            return "(nothing yet — this is the first action)"

        lines = []
        for h in history[-limit:]:
            target = f' "{h["target"]}"' if h.get("target") else ""
            value = f" = {h['value']!r}" if h.get("value") else ""
            if h.get("blocked"):
                status = f"BLOCKED BY SAFETY POLICY: {h.get('error', '')}"
            elif h.get("ok"):
                status = "ok"
            else:
                status = f"FAILED: {str(h.get('error', ''))[:110]}"
            lines.append(f"{h.get('step', '?')}. {h.get('action', '')}{target}{value} — {status}")
        return "\n".join(lines)

    async def decide_agent_action(
        self,
        use_case: str,
        brief_text: str,
        milestones: List[Dict[str, Any]],
        current_milestone: Optional[str],
        snapshot: Dict[str, Any],
        history: List[Dict[str, Any]],
        persona: Optional[str] = None,
        test_data: Optional[Dict[str, Any]] = None,
        steps_remaining: int = 0,
        evaluator_note: str = "",
    ) -> Dict[str, Any]:
        """
        Choose the single next action in pursuit of the use case.

        Elements are addressed by the `ref` browser_agent.snapshot() stamped
        into the DOM, so the model's choice and the performed action cannot
        diverge. The returned `expect` is a one-line prediction of what should
        change on screen -- agent_loop.py checks it against the actual screen
        fingerprint afterwards, which catches a click that silently did
        nothing without spending another vision call to notice.
        """
        persona_label = persona if persona else "the target user"

        element_lines = []
        for e in snapshot.get("elements", []):
            bits = [f"{e['ref']}", f"[{e['role']}]", f'"{e.get("name", "")}"']
            if e.get("value"):
                bits.append(f"value={e['value']!r}")
            if not e.get("enabled", True):
                bits.append("DISABLED")
            element_lines.append("- " + " ".join(bits))
        elements_text = "\n".join(element_lines) or "(none detected)"

        milestone_lines = []
        for m in milestones:
            status = m.get("status", "pending")
            marker = {"done": "[x]", "abandoned": "[-]", "active": "[>]"}.get(status, "[ ]")
            signal = f" — done when: {m['success_signal']}" if m.get("success_signal") else ""
            milestone_lines.append(f"{marker} {m['name']}{signal}")
        milestones_text = "\n".join(milestone_lines) or "(no plan — work directly toward the task)"

        test_data_text = ""
        if test_data:
            pairs = "\n".join(f"- {k}: {v}" for k, v in test_data.items() if v not in (None, ""))
            if pairs:
                test_data_text = (
                    "\nUse EXACTLY these values wherever the application asks for them — they are known "
                    f"to work in this test environment:\n{pairs}\n"
                )

        brief_section = f"\nBRIEF (business context for this task):\n{brief_text}\n" if brief_text else ""
        note_section = (
            f"\nThe progress evaluator just reviewed the run and said: {evaluator_note}\n"
            if evaluator_note else ""
        )
        budget_note = (
            f"\nYou have about {steps_remaining} actions left in this run — prefer the most direct route.\n"
            if 0 < steps_remaining <= 10 else ""
        )

        system_prompt = f"""You are driving a real browser through a live web application to carry out a task end to end, as the **{persona_label}** persona. The whole run is being screenshotted to produce a user manual, so take the route a real {persona_label} would take, not a clever shortcut.

TASK: {use_case}
{brief_section}
PLAN (your own milestones; [x] done, [>] current, [-] abandoned):
{milestones_text}
{test_data_text}{note_section}{budget_note}
CURRENT SCREEN
url: {snapshot.get('url', '')}
title: {snapshot.get('title', '')}

Accessibility tree:
{snapshot.get('aria_tree', '(unavailable)')}

Interactive elements you can act on (address them by their ref):
{elements_text}

Recent actions (read the failures and do something DIFFERENT):
{self._render_history(history)}

Decide the SINGLE next action. Respond with STRICT JSON:
{{"action": "click"|"fill"|"select"|"press"|"check"|"goto"|"done"|"give_up",
  "ref": "ref_N (required for every action except goto/done/give_up)",
  "value": "text to type, option label, key to press, or URL for goto",
  "milestone": "which milestone above this action serves",
  "expect": "one line: what should visibly change on screen if this works",
  "reasoning": "one short sentence"}}

Rules:
- Address elements ONLY by a ref shown above. Never invent one, and never reuse a ref from an earlier step — they are re-issued after every action.
- A DISABLED element cannot be acted on. Satisfy whatever enables it first (fill the required fields before the Search button becomes clickable).
- Multi-part date fields (DD / MMM / YYYY) must each be filled separately.
- Where the brief states a rule that applies to a choice on screen (a fare class, a product tier, an approval path), follow it.
- If the application is showing a sign-in screen, sign in first using the values above.
- Do not wander. Every action should serve the current milestone or unblock the next one.
- Answer "done" only when the TASK as a whole is complete and the screen shows its confirmation. An independent evaluator will check this, so a premature "done" only wastes a step.
- Answer "give_up" only if the task is genuinely unreachable — a hard block such as a required credential you do not have, a payment wall, or a CAPTCHA. Say which in your reasoning."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": "What should I do next?"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{snapshot.get('screenshot_b64', '')}"}},
            ]},
        ]

        try:
            response = await model_router.complete(
                self.navigation_client,
                self.navigation_model,
                messages=messages,
                temperature=0.2,
                max_tokens=500,
                response_format={"type": "json_object"},
            )
            decision = json.loads(response.choices[0].message.content)
        except Exception as e:
            return {
                "action": "give_up",
                "ref": "",
                "value": "",
                "milestone": current_milestone or "",
                "expect": "",
                "reasoning": f"decision call failed: {str(e).strip().splitlines()[0][:120]}",
            }

        decision.setdefault("action", "give_up")
        decision.setdefault("ref", "")
        decision.setdefault("value", "")
        decision.setdefault("milestone", current_milestone or "")
        decision.setdefault("expect", "")
        decision.setdefault("reasoning", "")
        return decision

    async def evaluate_goal_progress(
        self,
        use_case: str,
        milestones: List[Dict[str, Any]],
        history: List[Dict[str, Any]],
        snapshot: Dict[str, Any],
        persona: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Judge, independently of the agent that acted, whether the task is
        complete and which milestones have genuinely been reached.

        Deliberately given no say in what to do next and no memory of the
        agent's stated intentions -- only the task, the trail, and what is on
        screen right now. Its bias is set toward "not yet": a run that stops
        one screen early produces a manual missing its final step, which is
        obvious and fixable, whereas a run that stops on the wrong screen and
        calls it success produces a confidently wrong manual, which is not.
        """
        milestone_lines = "\n".join(
            f"{i}. {m['name']}"
            + (f" — done when: {m['success_signal']}" if m.get("success_signal") else "")
            + f" (currently: {m.get('status', 'pending')})"
            for i, m in enumerate(milestones)
        ) or "(no milestones defined)"

        persona_label = persona if persona else "the target user"

        system_prompt = f"""You are the independent progress evaluator for an autonomous browser agent. The agent is carrying out a task in a live web application as the **{persona_label}** persona. You did NOT choose its actions and you are not deciding what it does next — you only judge what has actually been accomplished.

TASK: {use_case}

MILESTONES:
{milestone_lines}

WHAT THE AGENT HAS DONE:
{self._render_history(history, limit=20)}

THE SCREEN RIGHT NOW
url: {snapshot.get('url', '')}
title: {snapshot.get('title', '')}

Accessibility tree:
{(snapshot.get('aria_tree') or '(unavailable)')[:2500]}

Judge from the attached screenshot and the evidence above — not from what the agent said it was trying to do.

Respond with STRICT JSON:
{{"achieved": true|false,
  "completed_milestones": [0, 1],
  "blocked": true|false,
  "blocker": "if blocked, what is stopping it (login wall, CAPTCHA, payment, missing data, dead end)",
  "note": "one sentence of guidance for the agent's next move, or a short reason for your verdict"}}

Rules:
- "achieved" is true ONLY when the FULL task is complete and the current screen confirms it (a confirmation screen, a created record, a success message). Partial progress is not achievement.
- "completed_milestones" lists every milestone index whose success signal is genuinely satisfied by the evidence — include ones marked done previously if they still hold, and omit any you cannot verify.
- Set "blocked" only for a hard external obstacle the agent cannot work around by choosing a different element. Repeated fumbling is not a block.
- When in doubt, say not achieved. Stopping early on the right screen is recoverable; stopping on the wrong screen and calling it success is not."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": "Has the task been achieved?"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{snapshot.get('screenshot_b64', '')}"}},
            ]},
        ]

        try:
            response = await model_router.complete(
                self.navigation_client,
                self.navigation_model,
                messages=messages,
                temperature=0.1,
                max_tokens=400,
                response_format={"type": "json_object"},
            )
            verdict = json.loads(response.choices[0].message.content)
        except Exception as e:
            # A failed evaluation must never end a run as "achieved" -- the
            # safe default is "keep going", which the step budget bounds anyway.
            return {
                "achieved": False,
                "completed_milestones": [],
                "blocked": False,
                "blocker": "",
                "note": f"(evaluator unavailable: {str(e).strip().splitlines()[0][:100]})",
            }

        completed = [
            i for i in verdict.get("completed_milestones", [])
            if isinstance(i, int) and 0 <= i < len(milestones)
        ]
        return {
            "achieved": bool(verdict.get("achieved")),
            "completed_milestones": completed,
            "blocked": bool(verdict.get("blocked")),
            "blocker": str(verdict.get("blocker", ""))[:200],
            "note": str(verdict.get("note", ""))[:300],
        }

    async def stream_response(
        self,
        query: str,
        context_chunks: List[Dict[str, Any]],
        conversation_history: Optional[List[Dict[str, str]]] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream a RAG response token-by-token via async generator.
        Used for WebSocket streaming.
        """
        conversation_history = conversation_history or []

        system_prompt = (
            "You are an expert AI research assistant. Answer questions based on the "
            "provided context documents. Use [Source N] citations. Be thorough but concise. "
            "Use markdown formatting."
        )
        context_text = self._build_context_prompt(context_chunks)

        messages = [
            {"role": "system", "content": system_prompt + "\n\n" + context_text}
        ]

        for msg in conversation_history[-10:]:
            messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append({"role": "user", "content": query})

        stream = await model_router.complete(
            self.client,
            self.model,
            messages=messages,
            temperature=0.3,
            max_tokens=2000,
            stream=True,
        )

        async for chunk in stream:
            if len(chunk.choices) > 0 and chunk.choices[0].delta.content is not None:
                yield chunk.choices[0].delta.content
