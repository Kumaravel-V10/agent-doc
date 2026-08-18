"""
One-time knowledge-base hygiene pass:
  1. Remove data/documents.json entries left over from an accidentally-ingested
     .git directory (they all failed with "Unsupported file type" and never
     reached the vector/BM25 index, so this is just list cleanup).
  2. Remove duplicate document entries (documents ingested more than once,
     e.g. from re-running import_docs.py), keeping the earliest one.
  3. Remove the duplicate embedded chunks those re-ingestions created in
     Qdrant (same source_file + chunk_id, different point ids). The FastAPI
     server rehydrates its in-memory BM25 index from Qdrant on startup, so
     restart it afterward to pick up the deduplicated chunks.

Safe to re-run; it's a no-op if the knowledge base is already clean.
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from server.data.document_store import DocumentStore
from server.engine.vector_store import VectorStore

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def main():
    doc_store = DocumentStore(os.path.join(DATA_DIR, "documents.json"))
    vector_store = VectorStore()

    # ── 1 & 2: clean up data/documents.json ──────────────────────────────
    docs = doc_store.list_all()
    seen_filenames = set()
    kept, dropped_failed, dropped_dupes = 0, 0, 0

    for d in docs:
        status = d.get("status", "")
        filename = d.get("filename", "")

        if status.startswith("failed: Unsupported file type"):
            doc_store.delete(d["id"])
            dropped_failed += 1
            continue

        if filename in seen_filenames:
            doc_store.delete(d["id"])
            dropped_dupes += 1
            continue

        seen_filenames.add(filename)
        kept += 1

    print(f"documents.json: kept {kept}, dropped {dropped_failed} failed .git artifacts, "
          f"dropped {dropped_dupes} duplicate entries.")

    # ── 3: de-duplicate embedded chunks in Qdrant ────────────────────────
    points = vector_store.scroll_all()
    seen_chunks = {}
    duplicate_ids = []

    for p in points:
        payload = p["payload"] or {}
        key = (payload.get("source_file"), payload.get("chunk_id"))
        if key in seen_chunks:
            duplicate_ids.append(p["id"])
        else:
            seen_chunks[key] = p["id"]

    if duplicate_ids:
        vector_store.remove_vectors(duplicate_ids)
    print(f"Qdrant: {len(points)} points scanned, removed {len(duplicate_ids)} duplicate chunk vectors, "
          f"{vector_store.count()} remain.")
    print("Restart the FastAPI server so it rehydrates the in-memory BM25 index from the "
          "deduplicated chunks (done automatically on startup).")


if __name__ == "__main__":
    main()
