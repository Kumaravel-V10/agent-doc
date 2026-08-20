import os
import asyncio
from datetime import datetime

from .engine.document_parser import DocumentParser
# The shared engine singletons. Building fresh ones here used to raise
# "Storage folder ... is already accessed by another instance of Qdrant client"
# as soon as /api/upload imported this module, which broke every upload through
# the API; and chunks indexed into a private BM25 instance were invisible to the
# one the API searched. See server/deps.py.
from .deps import bm25_search, chunker, doc_store, index_chunks, vector_store, DATA_DIR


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

        # Embed and index into both halves of the hybrid retriever
        index_chunks(chunks)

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
