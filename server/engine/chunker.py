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
        chunks = []
        filename = parsed_doc["metadata"]["filename"]
        
        for page in parsed_doc["metadata"]["pages"]:
            page_num = page["page_num"]
            text = page["text"]
            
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
                    "token_count": chunk.token_count
                })
                
        return chunks
