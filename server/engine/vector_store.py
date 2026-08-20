from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance, VectorParams, PointStruct, PointIdsList,
    Filter, FieldCondition, MatchValue,
)
import numpy as np
import uuid
import os
from typing import List, Dict, Tuple, Any

from .embedding_engine import EMBEDDING_DIM


class EmbeddingDimensionMismatch(RuntimeError):
    """The embedding model and the existing collection disagree on width.

    Raised eagerly and by name because the alternative is what this codebase
    actually shipped: switching embedding models left a 384-wide collection on
    disk, and every ingest then died with "could not broadcast input array from
    shape (3072,) into shape (384,)" — a numpy error that says nothing about
    the real cause or the fix.
    """


class VectorStore:
    def __init__(self, dim: int = EMBEDDING_DIM, collection_name: str = "documents"):
        self.dim = dim
        self.collection_name = collection_name
        data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data")
        self.qdrant_path = os.path.join(data_dir, "qdrant_store")
        os.makedirs(self.qdrant_path, exist_ok=True)

        self.client = QdrantClient(path=self.qdrant_path)

        # Create collection if it doesn't exist
        collections = self.client.get_collections().collections
        if not any(c.name == self.collection_name for c in collections):
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
            )
        else:
            self._assert_dimension()

    def _assert_dimension(self):
        """Fail loudly at startup if the on-disk collection is the wrong width."""
        try:
            info = self.client.get_collection(self.collection_name)
            params = info.config.params.vectors
            existing = params.size if hasattr(params, "size") else None
        except Exception:
            return  # never let an introspection quirk block startup
        if existing is not None and existing != self.dim:
            raise EmbeddingDimensionMismatch(
                f"Collection '{self.collection_name}' at {self.qdrant_path} stores "
                f"{existing}-dimensional vectors, but the configured embedding model "
                f"produces {self.dim}. The embedding model changed since this index "
                f"was built. Delete the qdrant_store directory and re-run "
                f"import_docs.py to rebuild it."
            )

    def add_vectors(self, vectors: np.ndarray, metadata_list: List[Dict[str, Any]]):
        if len(vectors) != len(metadata_list):
            raise ValueError("Number of vectors and metadata items must match")

        if len(vectors) and len(np.asarray(vectors[0]).ravel()) != self.dim:
            raise EmbeddingDimensionMismatch(
                f"Embedding model returned {len(np.asarray(vectors[0]).ravel())}-dimensional "
                f"vectors but collection '{self.collection_name}' expects {self.dim}. "
                f"Check EMBEDDING_MODEL, then delete the qdrant_store directory and re-run "
                f"import_docs.py to rebuild the index."
            )

        points = []
        for vec, meta in zip(vectors, metadata_list):
            point_id = str(uuid.uuid4())
            # Convert numpy array to list
            vec_list = vec.tolist()
            points.append(PointStruct(id=point_id, vector=vec_list, payload=meta))
            
        self.client.upsert(
            collection_name=self.collection_name,
            points=points
        )

    def search(self, query_vector: np.ndarray, top_k: int = 5) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
        # Qdrant expects a list of floats
        if len(query_vector.shape) > 1:
            query_vector = query_vector.flatten()
            
        response = self.client.query_points(
            collection_name=self.collection_name,
            query=query_vector.tolist(),
            limit=top_k
        )
        results = response.points
        
        distances = np.array([res.score for res in results])
        results_metadata = [res.payload for res in results]
        
        return distances, results_metadata

    def remove_vectors(self, ids: List[str]):
        if not ids:
            return
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=PointIdsList(points=ids),
        )

    def scroll_all(self, batch_size: int = 256) -> List[Dict[str, Any]]:
        """Fetch every point's id + payload from the collection (no similarity search)."""
        points = []
        offset = None
        while True:
            batch, offset = self.client.scroll(
                collection_name=self.collection_name,
                limit=batch_size,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            points.extend({"id": p.id, "payload": p.payload} for p in batch)
            if offset is None:
                break
        return points

    def scroll_where(self, conditions: Dict[str, Any], limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch payloads matching exact field values — no similarity involved.

        Used when the caller knows precisely what it wants ("every chunk for
        feature F1.3"), which is more reliable than embedding a query and
        hoping the right chunks rank highly.
        """
        if not conditions:
            return []
        must = [
            FieldCondition(key=key, match=MatchValue(value=value))
            for key, value in conditions.items()
        ]
        points, _ = self.client.scroll(
            collection_name=self.collection_name,
            scroll_filter=Filter(must=must),
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return [p.payload for p in points]

    def count(self) -> int:
        return self.client.count(collection_name=self.collection_name).count

    def save(self, path: str):
        # Qdrant local disk mode automatically persists to disk.
        pass

    def load(self, path: str):
        # Automatically loaded by QdrantClient(path=...)
        pass
