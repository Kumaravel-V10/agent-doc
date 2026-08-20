from rank_bm25 import BM25Okapi
from typing import List, Dict, Any


class BM25Search:
    """Keyword half of the hybrid retriever.

    Indexing is idempotent by chunk_id. It has to be: this index has no on-disk
    persistence, so it gets rehydrated from Qdrant on startup and topped up by
    the upload worker, and more than one caller has historically indexed the
    same chunks. A duplicated corpus does not merely double-weight terms — the
    same chunk occupies several result slots, so a top-5 silently degrades to a
    top-3, and RRF fusion in retriever.py treats the copies as independent
    ranked hits and over-scores them.
    """

    def __init__(self):
        self.bm25 = None
        self.documents: List[Dict[str, Any]] = []
        self.corpus: List[List[str]] = []
        self._seen_ids = set()

    def _tokenize(self, text: str) -> List[str]:
        return text.lower().split()

    @staticmethod
    def _identity(chunk: Dict[str, Any]) -> str:
        """Stable identity for a chunk.

        chunk_id is unique per source file and position. Chunks without one
        fall back to their text, which at worst collapses two genuinely
        identical passages — harmless, since they would rank identically.
        """
        return chunk.get("chunk_id") or chunk.get("text", "")

    def add_documents(self, chunks: List[Dict[str, Any]]) -> int:
        """Add chunks not already indexed. Returns how many were new."""
        fresh = []
        for chunk in chunks:
            identity = self._identity(chunk)
            if not identity or identity in self._seen_ids:
                continue
            self._seen_ids.add(identity)
            fresh.append(chunk)

        if not fresh:
            return 0

        self.documents.extend(fresh)
        self.rebuild_index()
        return len(fresh)

    def clear(self):
        """Drop the whole index — used when rebuilding from scratch."""
        self.documents = []
        self.corpus = []
        self._seen_ids = set()
        self.bm25 = None

    def rebuild_index(self):
        if not self.documents:
            self.bm25 = None
            self.corpus = []
            return

        self.corpus = [self._tokenize(doc["text"]) for doc in self.documents]
        self.bm25 = BM25Okapi(self.corpus)

    def search(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        if not self.bm25:
            return []

        tokenized_query = self._tokenize(query)
        scores = self.bm25.get_scores(tokenized_query)

        # Get top k indices
        top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]

        results = []
        for idx in top_indices:
            if scores[idx] > 0:
                doc = self.documents[idx].copy()
                doc["score"] = scores[idx]
                results.append(doc)

        return results
