from typing import List, Dict, Any
import os
from chonkie import TokenChunker

class Chunker:
    def __init__(self, chunk_size: int = 512, overlap: int = 50):
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.semantic_chunker = TokenChunker(
            chunk_size=chunk_size,
            chunk_overlap=overlap,
        )

    def chunk_document(self, parsed_doc: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Split a parsed document into embeddable chunks.

        Two paths:
          * A parser that already knows the right chunk boundaries supplies
            "prechunked" and those are used verbatim — a spreadsheet row is a
            complete unit, and token-splitting one would cut its acceptance
            criteria away from the behaviour they constrain.
          * Everything else is token-chunked per page/section, with each page's
            "extra" metadata (heading path, document role) copied onto every
            chunk it produces so retrieval can filter on it later.
        """
        metadata = parsed_doc["metadata"]
        prechunked = metadata.get("prechunked")
        if prechunked:
            return prechunked

        chunks = []
        filename = metadata["filename"]
        doc_role = metadata.get("doc_role")

        for page in metadata["pages"]:
            page_num = page["page_num"]
            text = page["text"]
            extra = dict(page.get("extra") or {})
            if doc_role and "doc_role" not in extra:
                extra["doc_role"] = doc_role

            # Use Chonkie to do semantic chunking instead of naive word splitting
            semantic_chunks = self.semantic_chunker.chunk(text)

            for i, chunk in enumerate(semantic_chunks):
                chunks.append({
                    "chunk_id": f"{filename}_p{page_num}_{i}",
                    "text": chunk.text,
                    "source_file": filename,
                    "page_num": page_num,
                    "position": i,
                    # Fallback counts for legacy properties
                    "char_start": 0,
                    "char_end": len(chunk.text),
                    "token_count": chunk.token_count,
                    **extra,
                })

        return chunks
