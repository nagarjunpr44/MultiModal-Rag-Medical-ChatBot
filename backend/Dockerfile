FROM python:3.11-slim

WORKDIR /app

# libgl/glib: OpenCV, pulled in by Docling. build-essential: fallback for any dependency without a wheel.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

# Requirements first so a code change doesn't reinstall torch
COPY requirements.txt .
RUN uv pip install --system --no-cache -r requirements.txt

# Bake the models into the image: without this the first request downloads ~200MB from Hugging Face,
# and a container without internet access never answers at all. Keep the names in sync with
# app/core/config.py (EMBED_MODEL), app/rag/retrieve.py (reranker) and app/rag/ingest.py (TOKENIZER).
ENV HF_HOME=/opt/hf
ARG EMBED_MODEL=abhinand/MedEmbed-small-v0.1
RUN python -c "\
from sentence_transformers import SentenceTransformer, CrossEncoder; \
from transformers import AutoTokenizer; \
SentenceTransformer('${EMBED_MODEL}'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2'); \
AutoTokenizer.from_pretrained('BAAI/bge-small-en-v1.5')"

COPY app ./app
COPY scripts ./scripts

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
