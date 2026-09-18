"""The RAG pipeline, end to end.

    question + history
      -> retrieve.retrieve()   rewrite -> hybrid search -> rerank -> gate -> select
      -> generate.stream()     numbered sources -> LLM -> citations from [n] markers

Each stage lives in app/rag/ and is independently testable; this file is only the entry point the
API routes call. The service stays DB-free: loading and saving chat history belongs to the routes.
"""
from typing import Iterator, Sequence

from langsmith import trace

from app.rag import generate, retrieve


class RAGService:
    def get_answer(self, question: str, history: Sequence[tuple[str, str]] = (),
                   image: str | None = None) -> tuple[str, list[dict]]:
        """Blocking variant: the whole answer plus its citations."""
        answer, citations = [], []
        for kind, payload in self.stream_answer(question, history, image):
            if kind == "content":
                answer.append(payload)
            elif kind == "citations":
                citations = payload
        return "".join(answer), citations

    def stream_answer(self, question: str, history: Sequence[tuple[str, str]] = (),
                      image: str | None = None) -> Iterator[tuple[str, object]]:
        """Yields ("run_id", id), then ("content", token) per token, then one ("citations", [...]).

        The run id is what a thumbs-up later attaches to, so a rating in the UI lands on the exact
        trace that produced the answer.
        """
        with trace(name="medibot_answer", run_type="chain", inputs={"question": question}) as run:
            yield "run_id", str(run.id)
            answer = []
            found = retrieve.retrieve(question, history)
            for kind, payload in generate.stream(question, found, history, image):
                if kind == "content":
                    answer.append(payload)
                yield kind, payload
            run.end(outputs={"answer": "".join(answer)})


# Singleton: the models behind it (reranker, embedder) are expensive to load
rag_service = RAGService()
