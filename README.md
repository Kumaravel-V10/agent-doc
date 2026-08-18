# 🧠 RAG Agent Tool — Document Intelligence Platform

A full-stack **Retrieval-Augmented Generation (RAG)** platform that lets you upload documents, store them as vectors, retrieve relevant content via semantic search, chat with your documents, and generate new documents from your knowledge base.

## ✨ Features

| Feature | Description |
|:---|:---|
| 📤 **Document Upload** | Upload PDF, DOCX, TXT, and Markdown files with automatic parsing and chunking |
| 💾 **Vector Storage** | FAISS-powered vector store with sentence-transformers embeddings (all-MiniLM-L6-v2) |
| 🔍 **Hybrid Search** | Combined vector similarity + BM25 keyword search with Reciprocal Rank Fusion |
| 💬 **Document Chat** | Conversational RAG with GPT-4o, citations, and streaming responses |
| 📝 **Document Generator** | Create new documents (summaries, reports, analyses) synthesized from your knowledge base |
| 🤖 **Agentic RAG** | Multi-step reasoning with query transformation, relevance evaluation, and self-correction |

## 🏗️ Architecture

```
User Query → Query Classification → Query Transformation
    → Hybrid Retrieval (Vector + BM25 + RRF)
    → Relevance Evaluation → Self-Correction Loop
    → GPT-4o Generation → Response with Citations
```

## 🚀 Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env and add your OpenAI API key
```

### 3. Run the Server

```bash
uvicorn server.main:app --reload --host 0.0.0.0 --port 8000
```

### 4. Open the App

Navigate to **http://localhost:8000** in your browser.

## 🔧 Configuration

| Variable | Default | Description |
|:---|:---|:---|
| `OPENAI_API_KEY` | *(required)* | Your OpenAI API key |
| `OPENAI_MODEL` | `gpt-4o` | LLM model for chat and generation |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Local embedding model (no API key needed) |
| `CHUNK_SIZE` | `512` | Target chunk size in words |
| `CHUNK_OVERLAP` | `50` | Overlap between chunks in words |

## 📁 Project Structure

```
rag/
├── server/                         # Python/FastAPI backend
│   ├── main.py                     # API server + WebSocket
│   ├── engine/
│   │   ├── document_parser.py      # Multi-format document parsing
│   │   ├── chunker.py              # Semantic chunking engine
│   │   ├── embedding_engine.py     # sentence-transformers embeddings
│   │   ├── vector_store.py         # FAISS vector storage
│   │   ├── bm25_search.py          # BM25 keyword search
│   │   ├── retriever.py            # Hybrid retrieval + RRF
│   │   ├── generator.py            # GPT-4o generation + streaming
│   │   └── agent_orchestrator.py   # Agentic RAG controller
│   └── data/
│       ├── document_store.py       # Document metadata persistence
│       └── conversation_store.py   # Chat history storage
├── public/                         # Frontend (dark-mode SPA)
│   ├── index.html
│   ├── css/style.css
│   └── js/
│       ├── app.js
│       └── components/
│           ├── dashboard.js
│           ├── upload.js
│           ├── chat.js
│           ├── generator.js
│           └── search.js
├── data/                           # Runtime data (auto-created)
├── requirements.txt
└── .env.example
```

## 🔬 R&D Innovations

### Hybrid Retrieval with RRF
Combines dense vector search (semantic similarity) with sparse BM25 keyword search using **Reciprocal Rank Fusion** — capturing both conceptual meaning and exact term matches.

### Agentic RAG Pipeline
The orchestrator implements a multi-step reasoning pipeline:
1. **Query Classification** — Categorizes queries as simple/moderate/complex
2. **Query Transformation** — Rewrites queries for optimal retrieval
3. **Iterative Retrieval** — Up to 3 self-correction loops
4. **Relevance Evaluation** — LLM-scored relevance checking
5. **Multi-hop Reasoning** — Decomposes complex queries into sub-queries

### Document Generation
Not just retrieval — the system can **create new documents** (summaries, reports, tutorials) synthesized from your uploaded knowledge base with proper source citations.

## 📋 API Reference

| Endpoint | Method | Description |
|:---|:---|:---|
| `/api/upload` | POST | Upload a document (multipart form) |
| `/api/documents` | GET | List all documents |
| `/api/documents/{id}` | DELETE | Delete a document |
| `/api/search` | POST | Semantic/hybrid search |
| `/api/chat` | POST | Chat with documents (RAG) |
| `/api/generate` | POST | Generate a new document |
| `/api/conversations` | GET | List conversations |
| `/api/stats` | GET | System statistics |
| `/ws/chat` | WebSocket | Streaming chat |
