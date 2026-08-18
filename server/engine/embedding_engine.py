import numpy as np
import os
import openai
from dotenv import load_dotenv

load_dotenv()

# text-embedding-3-large produces 3072-dimensional vectors
EMBEDDING_DIM = 3072


class EmbeddingEngine:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(EmbeddingEngine, cls).__new__(cls)
            cls._instance._client = None
            cls._instance._model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")
            print(f"[INFO] EmbeddingEngine using Azure OpenAI model: {cls._instance._model}")
        return cls._instance

    @property
    def client(self) -> openai.AzureOpenAI:
        if self._client is None:
            self._client = openai.AzureOpenAI(
                api_key=os.getenv("AZURE_OPENAI_API_KEY"),
                api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01"),
                azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
            )
        return self._client

    def embed_text(self, text: str) -> np.ndarray:
        response = self.client.embeddings.create(input=[text], model=self._model)
        embedding = np.array(response.data[0].embedding, dtype=np.float32)
        norm = np.linalg.norm(embedding)
        if norm > 0:
            embedding = embedding / norm
        return embedding

    def embed_batch(self, texts: list[str]) -> np.ndarray:
        response = self.client.embeddings.create(input=texts, model=self._model)
        # API returns embeddings in the same order as input
        embeddings = np.array([d.embedding for d in response.data], dtype=np.float32)
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms[norms == 0] = 1
        embeddings = embeddings / norms
        return embeddings
