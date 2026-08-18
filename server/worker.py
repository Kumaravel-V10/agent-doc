import os
import asyncio
from datetime import datetime
from dotenv import load_dotenv

from .engine.document_parser import DocumentParser
from .engine.chunker import Chunker
from .engine.embedding_engine import EmbeddingEngine
from .engine.vector_store import VectorStore
from .engine.bm25_search import BM25Search
from .data.document_store import DocumentStore

load_dotenv()

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
vector_store = VectorStore()
bm25_search = BM25Search()
doc_store = DocumentStore(os.path.join(DATA_DIR, "documents.json"))
chunker = Chunker(
    chunk_size=int(os.getenv("CHUNK_SIZE", "512")),
    overlap=int(os.getenv("CHUNK_OVERLAP", "50")),
)

async def process_document_task(ctx, filepath: str, filename: str, doc_id: str):
    """Background task to parse, chunk, embed, and index a document."""
    try:
        # Load meta
        meta = doc_store.get(doc_id)
        if meta:
            meta["status"] = "processing"
            doc_store.update(doc_id, meta)

        # Parse document
        parsed = DocumentParser.parse(filepath, filename)

        # Chunk document
        chunks = chunker.chunk_document(parsed)

        # Generate embeddings
        embedding_engine = EmbeddingEngine()
        embeddings = embedding_engine.embed_batch([c["text"] for c in chunks])

        # Add to vector store and BM25 index
        vector_store.add_vectors(embeddings, chunks)
        bm25_search.add_documents(chunks)

        # Update metadata to processed
        if meta:
            meta["status"] = "processed"
            meta["chunk_count"] = len(chunks)
            meta["word_count"] = parsed["metadata"]["word_count"]
            meta["page_count"] = parsed["metadata"]["page_count"]
            doc_store.update(doc_id, meta)

    except Exception as e:
        meta = doc_store.get(doc_id)
        if meta:
            meta["status"] = f"failed: {str(e)}"
            doc_store.update(doc_id, meta)
        raise e

class WorkerSettings:
    functions = [process_document_task]
    redis_settings = None  # Uses default localhost:6379
