"""
Agentic RAG Orchestrator — Multi-step reasoning with self-correction.

This module implements the core agentic pipeline:
1. Analyze & Transform query for better retrieval
2. Retrieve relevant context (hybrid search)
3. Evaluate retrieval quality
4. Self-correct: if retrieval is poor, reformulate and retry (up to 3 iterations)
5. Generate response with citations
"""

from typing import List, Dict, Any, Optional
from .retriever import Retriever
from .generator import Generator
import openai
import os


class AgentOrchestrator:
    """
    Orchestrates the full RAG pipeline with agentic capabilities:
    - Query analysis and transformation
    - Multi-hop reasoning
    - Self-correction loops
    - Citation tracking
    """

    def __init__(self, retriever: Retriever, generator: Generator):
        self.retriever = retriever
        self.generator = generator
        self._client = None
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o")
        self.max_iterations = 3

    @property
    def client(self):
        """Lazy initialization of OpenAI client."""
        if self._client is None:
            azure_key = os.getenv("AZURE_OPENAI_API_KEY")
            if azure_key:
                self._client = openai.AsyncAzureOpenAI(
                    api_key=azure_key,
                    api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01"),
                    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
                )
            else:
                api_key = os.getenv("OPENAI_API_KEY")
                if api_key:
                    self._client = openai.AsyncOpenAI(api_key=api_key)
                else:
                    self._client = openai.AsyncOpenAI(api_key="dummy")
        return self._client

    async def process_query(
        self,
        query: str,
        doc_ids: Optional[List[str]] = None,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Full agentic RAG pipeline with self-correction.
        """
        reasoning_steps = []
        history = history or []
        iteration = 0
        best_chunks = []
        transformed_query = query

        # Step 1: Analyze and classify the query
        reasoning_steps.append({
            "step": "query_analysis",
            "detail": f"Analyzing query: '{query[:100]}...'"
        })

        query_type = await self._classify_query(query)
        reasoning_steps.append({
            "step": "query_classification",
            "detail": f"Query type: {query_type}"
        })

        # Step 2: Transform query for better retrieval
        transformed_query = await self._transform_query(query, query_type)
        reasoning_steps.append({
            "step": "query_transformation",
            "detail": f"Transformed: '{transformed_query[:100]}...'"
        })

        # Step 3: Iterative retrieval with self-correction
        while iteration < self.max_iterations:
            iteration += 1
            reasoning_steps.append({
                "step": f"retrieval_attempt_{iteration}",
                "detail": f"Searching with query: '{transformed_query[:80]}...'"
            })

            # Retrieve chunks
            chunks = self.retriever.retrieve(transformed_query, top_k=10, mode="hybrid")
            
            if not chunks:
                reasoning_steps.append({
                    "step": f"retrieval_empty_{iteration}",
                    "detail": "No results found. Trying broader search..."
                })
                # Broaden the search
                transformed_query = query  # Fall back to original query
                chunks = self.retriever.retrieve(transformed_query, top_k=15, mode="bm25")

            if chunks:
                # Evaluate relevance
                relevance_score = await self._evaluate_relevance(query, chunks[:5])
                reasoning_steps.append({
                    "step": f"relevance_evaluation_{iteration}",
                    "detail": f"Relevance score: {relevance_score:.2f}"
                })

                if relevance_score >= 0.5 or iteration >= self.max_iterations:
                    best_chunks = chunks
                    break
                else:
                    # Self-correct: reformulate query
                    reasoning_steps.append({
                        "step": f"self_correction_{iteration}",
                        "detail": "Low relevance detected. Reformulating query..."
                    })
                    transformed_query = await self._reformulate_query(
                        query, transformed_query, chunks[:3]
                    )
            else:
                best_chunks = []
                break

        # Step 4: Multi-hop reasoning for complex queries
        if query_type == "complex" and best_chunks:
            reasoning_steps.append({
                "step": "multi_hop_reasoning",
                "detail": "Performing multi-hop reasoning for complex query..."
            })
            sub_queries = await self._decompose_query(query)
            additional_chunks = []
            for sq in sub_queries[:3]:  # Limit sub-queries
                sq_chunks = self.retriever.retrieve(sq, top_k=3, mode="hybrid")
                additional_chunks.extend(sq_chunks)
            
            # Merge and deduplicate
            seen_ids = {c["chunk"]["chunk_id"] for c in best_chunks if "chunk" in c and "chunk_id" in c.get("chunk", {})}
            for ac in additional_chunks:
                chunk_id = ac.get("chunk", {}).get("chunk_id")
                if chunk_id and chunk_id not in seen_ids:
                    best_chunks.append(ac)
                    seen_ids.add(chunk_id)

        # Step 5: Generate response
        reasoning_steps.append({
            "step": "generation",
            "detail": f"Generating response from {len(best_chunks)} context chunks..."
        })

        gen_result = await self.generator.generate_response(query, best_chunks, history)

        return {
            "response": gen_result["content"],
            "citations": gen_result["citations"],
            "reasoning_steps": reasoning_steps,
            "retrieval_stats": {
                "chunks_retrieved": len(best_chunks),
                "iterations": iteration,
                "query_type": query_type,
                "final_query": transformed_query,
            },
        }

    async def _classify_query(self, query: str) -> str:
        """Classify query complexity: simple, moderate, or complex."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Classify the following query into exactly one category: "
                            "'simple' (factual lookup), 'moderate' (needs synthesis from a few sources), "
                            "or 'complex' (multi-hop reasoning, comparison, or analysis). "
                            "Reply with ONLY the category word."
                        ),
                    },
                    {"role": "user", "content": query},
                ],
                temperature=0,
                max_completion_tokens=10,
            )
            classification = response.choices[0].message.content.strip().lower()
            if classification in ("simple", "moderate", "complex"):
                return classification
            return "moderate"
        except Exception:
            return "moderate"

    async def _transform_query(self, query: str, query_type: str) -> str:
        """Transform user query into a search-optimized version."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a search query optimizer. Rewrite the user's question "
                            "into a concise, keyword-rich search query that would retrieve "
                            "the most relevant document chunks. Remove filler words. "
                            "Keep the core intent. Reply with ONLY the rewritten query."
                        ),
                    },
                    {"role": "user", "content": query},
                ],
                temperature=0,
                max_completion_tokens=100,
            )
            return response.choices[0].message.content.strip()
        except Exception:
            return query

    async def _evaluate_relevance(self, query: str, chunks: List[Dict[str, Any]]) -> float:
        """Score how relevant the retrieved chunks are to the query (0.0 - 1.0)."""
        if not chunks:
            return 0.0

        chunk_texts = []
        for c in chunks[:5]:
            text = c.get("chunk", {}).get("text", "")
            if text:
                chunk_texts.append(text[:200])

        if not chunk_texts:
            return 0.0

        context_preview = "\n---\n".join(chunk_texts)

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Rate how relevant the following retrieved document chunks are "
                            "to answering the user's query. Reply with ONLY a number "
                            "between 0.0 (completely irrelevant) and 1.0 (highly relevant)."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Query: {query}\n\nRetrieved Chunks:\n{context_preview}",
                    },
                ],
                temperature=0,
                max_completion_tokens=10,
            )
            score_str = response.choices[0].message.content.strip()
            return min(1.0, max(0.0, float(score_str)))
        except Exception:
            return 0.7  # Assume decent relevance if evaluation fails

    async def _reformulate_query(
        self, original_query: str, previous_query: str, chunks: List[Dict[str, Any]]
    ) -> str:
        """Reformulate query based on what was retrieved (self-correction)."""
        chunk_preview = "\n".join(
            c.get("chunk", {}).get("text", "")[:100] for c in chunks[:3]
        )

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "The previous search query didn't retrieve relevant results. "
                            "Based on what was found, reformulate the query to better "
                            "capture the user's intent. Reply with ONLY the new query."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Original question: {original_query}\n"
                            f"Previous search: {previous_query}\n"
                            f"What was found (not relevant enough):\n{chunk_preview}"
                        ),
                    },
                ],
                temperature=0.3,
                max_completion_tokens=100,
            )
            return response.choices[0].message.content.strip()
        except Exception:
            return original_query

    async def _decompose_query(self, query: str) -> List[str]:
        """Decompose a complex query into sub-queries for multi-hop reasoning."""
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Break down this complex question into 2-3 simpler "
                            "sub-questions that, when answered together, would fully "
                            "answer the original. Reply with one sub-question per line."
                        ),
                    },
                    {"role": "user", "content": query},
                ],
                temperature=0.3,
                max_completion_tokens=200,
            )
            lines = response.choices[0].message.content.strip().split("\n")
            return [line.strip().lstrip("0123456789.-) ") for line in lines if line.strip()]
        except Exception:
            return [query]
