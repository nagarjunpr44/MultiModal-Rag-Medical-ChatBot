import base64
import os
from typing import Iterator, List, Sequence, Tuple
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from app.core.config import settings
from app.rag import index
from sentence_transformers import CrossEncoder

def encode_image(image_path: str) -> str:
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

# Groq vision model. qwen3.6-27b was retired (404); qwen3.8-27b is its replacement on both accounts.
LLM_MODEL = "qwen/qwen3.8-27b"
# Output cap. Groq allows 8,000 tokens/min per key (input + output), and its limiter counts part of the
# *requested* max_tokens up front, so an uncapped request eats the budget. Longest stored answer is ~900 tokens.
# Measured 2026-09-17: each attached image = 1,794 input tokens, regardless of image size.
LLM_MAX_TOKENS = 1024
# Candidates the reranker scores. Matches the eval, where 30 was enough to reach a 96% ceiling.
CANDIDATE_POOL = 30


def _groq_llm(api_key: str, max_retries: int) -> ChatGroq:
    return ChatGroq(
        model=LLM_MODEL,
        api_key=api_key,
        temperature=0,
        reasoning_effort="none",  # qwen emits chain-of-thought tokens by default; we want the answer only
        max_tokens=LLM_MAX_TOKENS,
        timeout=60,  # the SDK default is no timeout, which pins a threadpool worker forever
        max_retries=max_retries,
    )


class RAGService:
    def __init__(self):
        if settings.GROQ_API_KEY2:
            # Primary fails fast (no retries) so a 429 switches to the backup account immediately.
            # Streaming falls back too, as long as the error happens before the first token (429s do).
            self.llm = _groq_llm(settings.GROQ_API_KEY, max_retries=0).with_fallbacks(
                [_groq_llm(settings.GROQ_API_KEY2, max_retries=2)]
            )
        else:
            self.llm = _groq_llm(settings.GROQ_API_KEY, max_retries=2)
        # Retrieval lives in app/rag/index.py now (Qdrant hybrid); this service only reranks and generates.
        self.reranker = CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2', max_length=512)

    def _build_citations(self, metas: List[dict]) -> List[dict]:
        """Deduped page citations from the payloads of the chunks that survived reranking.

        Pages are stored 1-indexed by the Phase 1 ingest, matching what a PDF viewer shows.
        A chunk spanning pages is cited at its first page.
        """
        seen = set()
        citations = []
        for meta in metas:
            source, page = (meta or {}).get("source"), (meta or {}).get("page_start")
            if source is None or page is None:
                continue
            name = os.path.basename(source)
            if (name, page) in seen:
                continue
            seen.add((name, page))
            citations.append({"source": name, "page": page})
        return citations

    def _retrieve_and_rerank(self, question: str, n_results: int):
        """Stage 1: Qdrant hybrid search (dense + BM25, fused by RRF). Stage 2: cross-encoder rerank.

        Measured 2026-09-17 against the golden set: a correct page reaches the LLM for 83% of questions
        (was 76% on the old Chroma/CLIP path), and is in the candidate pool for 96% (was 80%).
        """
        candidates = index.search(question, limit=CANDIDATE_POOL, candidates=CANDIDATE_POOL // 2)
        if not candidates:
            return [], [], []

        scores = self.reranker.predict([[question, p.payload["text"]] for p in candidates])
        top = sorted(zip(scores, candidates), key=lambda x: x[0], reverse=True)[:n_results]

        texts = [p.payload["text"] for _, p in top]
        # ms-marco-MiniLM returns raw logits where ~0 is the relevant/irrelevant boundary. Without this
        # cut, off-topic questions ("who won the 2022 world cup") still get cited sources attached.
        citations = self._build_citations(p.payload for score, p in top if score > 0)
        # Retrieved figures return in Phase 3, rebuilt from Docling; the legacy image path is gone.
        return texts, citations, []

    def _build_system_prompt(self, context_text: str) -> str:
        return f"""You are an empathetic, highly capable clinical AI assistant designed to support medical professionals and patients.

        Instructions:
        1. You only handle medical, clinical, and health-related questions grounded in the provided Context Text and Context Images. You are not a general-purpose assistant.
        2. If the question is not medical in nature (e.g. sports, news, trivia, coding, entertainment), OR it is medical but the Context Text/Images contain nothing relevant to it, do NOT answer it and do NOT use outside/general knowledge to guess. Instead, briefly say you don't have that information in your knowledge base and recommend the user consult a qualified medical professional, then still close with the disclaimer below.
        3. For medical questions the context does cover, you may use your general medical knowledge to clarify, explain, or elaborate on the context to make the answer more helpful, but you must not contradict the provided context.
        4. Do NOT start your answers with phrases like "According to the provided context" or "Based on the text". Answer directly, confidently, and professionally, as a caring doctor would.
        5. Maintain a warm, empathetic, yet highly professional clinical tone.
        6. You MUST include a medical disclaimer at the absolute end of your response. It MUST be separated from the rest of your response by exactly one blank line, a markdown horizontal rule (---), and another blank line.

        Example formatting for the disclaimer:
        [Your clinical response here]

        ---

        *Disclaimer: I am an AI assistant. This information is for educational and clinical support purposes only and does not constitute professional medical advice, diagnosis, or treatment.*

        Context Text:
        {context_text}"""

    def _build_messages(self, question: str, texts: List[str], image_paths: List[str],
                        history: Sequence[Tuple[str, str]] = (), user_image: str = None) -> list:
        context_text = "\n\n---\n\n".join(texts) if texts else "No relevant medical text documents found."

        # Construct the Human Message (Multimodal)
        human_content = [{"type": "text", "text": question}]

        # Attach all retrieved images to the prompt
        for img_path in image_paths:
            if os.path.exists(img_path):
                base64_image = encode_image(img_path)
                human_content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{base64_image}"}
                })

        # Attach the user's own uploaded image (e.g. an X-ray) for this turn, already a data URL
        if user_image:
            human_content.append({"type": "image_url", "image_url": {"url": user_image}})

        messages = [SystemMessage(content=self._build_system_prompt(context_text))]

        # Inject Chat History
        for role, content in history:
            messages.append(HumanMessage(content=content) if role == "user" else AIMessage(content=content))

        # Current question (multimodal with images)
        messages.append(HumanMessage(content=human_content))
        return messages

    def get_answer(self, question: str, n_results: int = 3):
        texts, citations, image_paths = self._retrieve_and_rerank(question, n_results)
        response = self.llm.invoke(self._build_messages(question, texts, image_paths))
        return response.content, citations

    def stream_answer(self, question: str, history: Sequence[Tuple[str, str]] = (), image: str = None,
                      n_results: int = 3) -> Tuple[Iterator[str], List[dict]]:
        """Retrieve eagerly, then return (lazy token iterator, citations). Persistence is the caller's job."""
        texts, citations, image_paths = self._retrieve_and_rerank(question, n_results)
        messages = self._build_messages(question, texts, image_paths, history, image)
        tokens = (chunk.content for chunk in self.llm.stream(messages) if chunk.content)
        return tokens, citations


# Singleton instance
rag_service = RAGService()
