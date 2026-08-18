from rank_bm25 import BM25Okapi
from typing import List, Dict, Any

class BM25Search:
    def __init__(self):
        self.bm25 = None
        self.documents = []
        self.corpus = []

    def _tokenize(self, text: str) -> List[str]:
        return text.lower().split()

    def add_documents(self, chunks: List[Dict[str, Any]]):
        self.documents.extend(chunks)
        self.rebuild_index()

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
