import os
import sys
import uuid
import asyncio
from datetime import datetime
from dotenv import load_dotenv

# Add the current directory to sys.path so we can import from server
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from server.engine.document_parser import DocumentParser
from server.engine.chunker import Chunker
from server.engine.embedding_engine import EmbeddingEngine
from server.engine.vector_store import VectorStore
from server.engine.bm25_search import BM25Search
from server.data.document_store import DocumentStore

def main():
    load_dotenv()

    DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
    
    os.makedirs(DATA_DIR, exist_ok=True)
    
    print("Initializing components...")
    vector_store = VectorStore()
    bm25_search = BM25Search()
    doc_store = DocumentStore(os.path.join(DATA_DIR, "documents.json"))
    chunker = Chunker(
        chunk_size=int(os.getenv("CHUNK_SIZE", "512")),
        overlap=int(os.getenv("CHUNK_OVERLAP", "50")),
    )
    embedding_engine = EmbeddingEngine()

    # Recursively find all documents, skipping hidden/VCS directories (e.g. .git
    # from a checked-out submodule) and file types DocumentParser can't handle.
    SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm", ".txt", ".md"}

    def get_all_files(directory):
        file_paths = []
        for root, dirs, files in os.walk(directory):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for file in files:
                if os.path.splitext(file)[1].lower() in SUPPORTED_EXTENSIONS:
                    file_paths.append(os.path.join(root, file))
        return file_paths

    files_to_process = get_all_files(DOCS_DIR)
    
    if not files_to_process:
        print(f"No files found in {DOCS_DIR}")
        return
        
    print(f"Found {len(files_to_process)} files to process.")

    for filepath in files_to_process:
        filename = os.path.basename(filepath)
        doc_id = str(uuid.uuid4())
        
        print(f"\nProcessing {filename}...")
        
        try:
            # 1. Store initial metadata
            meta = {
                "id": doc_id,
                "filename": filename,
                "upload_date": datetime.utcnow().isoformat(),
                "status": "processing",
                "source": "bulk_import"
            }
            doc_store.add(meta)

            # 2. Parse document
            print("  Parsing...")
            parsed = DocumentParser.parse(filepath, filename)

            # 3. Chunk document
            print("  Chunking...")
            chunks = chunker.chunk_document(parsed)
            print(f"  Generated {len(chunks)} chunks.")

            # 4. Generate embeddings
            print("  Generating embeddings...")
            embeddings = embedding_engine.embed_batch([c["text"] for c in chunks])

            # 5. Add to vector store and BM25 index
            print("  Indexing into Qdrant & BM25...")
            vector_store.add_vectors(embeddings, chunks)
            bm25_search.add_documents(chunks)

            # 6. Update metadata
            # DocumentStore doesn't have update(), so we delete and re-add
            doc_store.delete(doc_id)
            meta["status"] = "processed"
            meta["chunk_count"] = len(chunks)
            meta["word_count"] = parsed["metadata"]["word_count"]
            meta["page_count"] = parsed["metadata"]["page_count"]
            doc_store.add(meta)
            
            print(f"  Successfully processed {filename}!")
            
        except Exception as e:
            print(f"  Error processing {filename}: {str(e)}")
            doc_store.delete(doc_id)
            meta["status"] = f"failed: {str(e)}"
            doc_store.add(meta)

    print("\nAll done!")

if __name__ == "__main__":
    main()
