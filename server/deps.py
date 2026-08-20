"""
The one place the shared engine singletons are constructed.

Both the API (server/main.py) and the upload worker (server/worker.py) need the
vector store, the keyword index and the document store. They used to build
their own copies, which broke in two ways:

  * Qdrant in local/on-disk mode takes an exclusive lock on its storage
    directory. worker.py's module-level VectorStore() therefore raised
    "Storage folder ... is already accessed by another instance of Qdrant
    client" the moment /api/upload imported it — so every upload through the
    API failed, and only the bulk import script ever populated the index.

  * BM25 has no on-disk persistence. Chunks indexed into the worker's instance
    were invisible to the API's instance, so an uploaded document stayed
    missing from keyword search until the next restart rehydrated it.

Importing these from one module fixes both: a single lock holder, and one
index that every code path reads and writes.
"""
import os

from dotenv import load_dotenv

from .engine.bm25_search import BM25Search
from .engine.chunker import Chunker
from .engine.generator import Generator
from .engine.retriever import Retriever
from .engine.vector_store import VectorStore
from .engine.agent_orchestrator import AgentOrchestrator
from .data.conversation_store import ConversationStore
from .data.document_store import DocumentStore

load_dotenv()

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DOCS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")
PUBLIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PUBLIC_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

vector_store = VectorStore()
bm25_search = BM25Search()
retriever = Retriever(vector_store, bm25_search)
generator = Generator()
orchestrator = AgentOrchestrator(retriever, generator)
doc_store = DocumentStore(os.path.join(DATA_DIR, "documents.json"))
conv_store = ConversationStore(os.path.join(DATA_DIR, "conversations.json"))
chunker = Chunker(
    chunk_size=int(os.getenv("CHUNK_SIZE", "512")),
    overlap=int(os.getenv("CHUNK_OVERLAP", "50")),
)


def index_chunks(chunks):
    """Index chunks into both halves of the hybrid retriever.

    BM25 de-duplicates by chunk_id, so calling this more than once with the
    same chunks is safe.
    """
    from .engine.embedding_engine import EmbeddingEngine

    if not chunks:
        return 0
    embeddings = EmbeddingEngine().embed_batch([c["text"] for c in chunks])
    vector_store.add_vectors(embeddings, chunks)
    bm25_search.add_documents(chunks)
    return len(chunks)
