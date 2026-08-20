"""
Hybrid Retriever — Combines vector similarity search with BM25 keyword search
using Reciprocal Rank Fusion (RRF) for optimal retrieval quality.
"""

from typing import List, Dict, Any
from .embedding_engine import EmbeddingEngine
from .vector_store import VectorStore
from .bm25_search import BM25Search


class Retriever:
    """
    Hybrid retrieval pipeline supporting:
    - Vector-only search (semantic similarity)
    - BM25-only search (keyword matching)
    - Hybrid search (RRF fusion of both)
    """

    def __init__(self, vector_store: VectorStore, bm25_search: BM25Search):
        self.vector_store = vector_store
        self.bm25_search = bm25_search
        self.embedding_engine = EmbeddingEngine()

    def retrieve(
        self, query: str, top_k: int = 5, mode: str = "hybrid"
    ) -> List[Dict[str, Any]]:
        """
        Retrieve relevant document chunks using the specified mode.
        
        Args:
            query: The search query text
            top_k: Number of results to return
            mode: "vector", "bm25", or "hybrid"
            
        Returns:
            List of { "chunk": metadata_dict, "score": float, "source": str }
        """
        results = []

        if mode in ("vector", "hybrid"):
            query_vector = self.embedding_engine.embed_text(query)
            distances, metadata = self.vector_store.search(query_vector, top_k * 2)
            for i, meta in enumerate(metadata):
                if i < len(distances):
                    results.append({
                        "chunk": meta,
                        "score": float(distances[i]),
                        "source": "vector",
                    })

        if mode in ("bm25", "hybrid"):
            bm25_results = self.bm25_search.search(query, top_k * 2)
            for doc in bm25_results:
                score = doc.pop("score", 0.0)
                results.append({
                    "chunk": doc,
                    "score": float(score),
                    "source": "bm25",
                })

        if mode == "hybrid" and results:
            results = self._reciprocal_rank_fusion(results, top_k)

        # Ensure serializable scores
        for r in results:
            r["score"] = round(float(r["score"]), 4)
            # Ensure chunk has text field surfaced for display
            if "chunk" in r and isinstance(r["chunk"], dict):
                r["text"] = r["chunk"].get("text", "")
                r["source_file"] = r["chunk"].get("source_file", "unknown")
                r["page_num"] = r["chunk"].get("page_num", 1)
                r["chunk_id"] = r["chunk"].get("chunk_id", "")

        return results[:top_k]

    def retrieve_for_feature(
        self, feature_id: str, query: str = "", top_k: int = 8
    ) -> List[Dict[str, Any]]:
        """Everything the knowledge base holds about one feature id.

        Exact-match first (the backlog rows carry feature_id, so they can be
        addressed directly), then topped up with a similarity pass when the
        caller also supplies a query. This is what keeps a generated
        "Functional description" anchored to the right acceptance criteria
        instead of to whichever chunk happened to embed nearby.
        """
        results: List[Dict[str, Any]] = []
        seen = set()

        for payload in self.vector_store.scroll_where({"feature_id": feature_id}, limit=top_k * 3):
            chunk_id = payload.get("chunk_id", "")
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            results.append({
                "chunk": payload,
                "score": 1.0,
                "source": "feature_id",
                "text": payload.get("text", ""),
                "source_file": payload.get("source_file", "unknown"),
                "page_num": payload.get("page_num", 1),
                "chunk_id": chunk_id,
            })

        if query and len(results) < top_k:
            for res in self.retrieve(query, top_k, "hybrid"):
                chunk_id = res.get("chunk_id", "")
                if chunk_id and chunk_id in seen:
                    continue
                seen.add(chunk_id)
                results.append(res)

        return results[:top_k]

    def _reciprocal_rank_fusion(
        self, results: List[Dict[str, Any]], top_k: int, k: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Reciprocal Rank Fusion (RRF) to combine vector and BM25 results.
        RRF score = sum(1 / (k + rank)) across all result lists.
        """
        fused_scores: Dict[str, float] = {}
        chunks_map: Dict[str, Dict[str, Any]] = {}

        # Group by source to compute per-list ranks
        vector_results = sorted(
            [r for r in results if r["source"] == "vector"],
            key=lambda x: x["score"],
            reverse=True,
        )
        bm25_results = sorted(
            [r for r in results if r["source"] == "bm25"],
            key=lambda x: x["score"],
            reverse=True,
        )

        for rank, res in enumerate(vector_results):
            chunk_id = res.get("chunk", {}).get("chunk_id", f"vec_{rank}")
            if chunk_id not in fused_scores:
                fused_scores[chunk_id] = 0.0
                chunks_map[chunk_id] = res["chunk"]
            fused_scores[chunk_id] += 1.0 / (k + rank)

        for rank, res in enumerate(bm25_results):
            chunk_id = res.get("chunk", {}).get("chunk_id", f"bm25_{rank}")
            if chunk_id not in fused_scores:
                fused_scores[chunk_id] = 0.0
                chunks_map[chunk_id] = res["chunk"]
            fused_scores[chunk_id] += 1.0 / (k + rank)

        fused_results = []
        for chunk_id, score in sorted(
            fused_scores.items(), key=lambda x: x[1], reverse=True
        ):
            fused_results.append({
                "chunk": chunks_map[chunk_id],
                "score": score,
                "source": "hybrid",
            })

        return fused_results[:top_k]
