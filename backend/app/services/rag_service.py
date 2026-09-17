"""The RAG pipeline, end to end.

    question + history
      -> retrieve.retrieve()   rewrite -> hybrid search -> rerank -> gate -> select
      -> generate.stream()     numbered sources -> LLM -> citations from [n] markers

Each stage lives in app/rag/ and is independently testable; this file is only the entry point the
API routes call. The service stays DB-free: loading and saving chat history belongs to the routes.
"""
from typing import Iterator, Sequence

from app.rag import generate, retrieve


class RAGService:
    def get_answer(self, question: str, history: Sequence[tuple[str, str]] = (),
                   image: str | None = None) -> tuple[str, list[dict]]:
        """Blocking variant: the whole answer plus its citations."""
        answer, citations = [], []
        for kind, payload in self.stream_answer(question, history, image):
            if kind == "content":
                answer.append(payload)
            else:
                citations = payload
        return "".join(answer), citations

    def stream_answer(self, question: str, history: Sequence[tuple[str, str]] = (),
                      image: str | None = None) -> Iterator[tuple[str, object]]:
        """Yields ("content", token) as the answer is written, then one ("citations", [...])."""
        found = retrieve.retrieve(question, history)
        return generate.stream(question, found, history, image)


# Singleton: the models behind it (reranker, embedder) are expensive to load
rag_service = RAGService()
