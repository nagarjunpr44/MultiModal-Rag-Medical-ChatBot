"""The search index: one Qdrant collection per embedding model, holding both vectors for every chunk.

  dense  - meaning (sentence-transformers embedding)
  bm25   - keywords, computed inside Qdrant (server-side inference, core feature since 1.15.2)

Hybrid search queries both and fuses them with Reciprocal Rank Fusion, in a single round trip.
Swapping the embedding model means building a new collection and moving the alias, so the app
never sees a half-built index.
"""
from dataclasses import dataclass, field
from functools import cache
from typing import Iterable

from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer

from app.core.config import settings

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_DIM = 384
EMBED_TAG = "bge-small-v1"  # part of the collection name: a model swap can't silently mix vector spaces
# bge models are trained with this instruction on the query side only
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

ALIAS = "medibot_chunks"  # what the app queries
COLLECTION = f"{ALIAS}_{EMBED_TAG}"  # what actually stores the data
BATCH = 128


@dataclass
class Chunk:
    """One retrievable piece of a document."""
    id: str  # uuid5 of (document_key, text): stable, so re-ingesting only changes what really changed
    text: str  # shown to the user and sent to the LLM
    embed_text: str  # text plus its heading path: what we embed and keyword-index
    payload: dict = field(default_factory=dict)


@cache
def client() -> QdrantClient:
    return QdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY, timeout=60)


@cache
def encoder() -> SentenceTransformer:
    return SentenceTransformer(EMBED_MODEL)


def embed(texts: list[str], is_query: bool = False) -> list[list[float]]:
    prepared = [QUERY_PREFIX + t for t in texts] if is_query else texts
    # normalized vectors so cosine distance behaves
    return encoder().encode(prepared, normalize_embeddings=True, batch_size=32).tolist()


def ensure_collection() -> None:
    """Create the collection (and its alias) once. Safe to call on every run."""
    if client().collection_exists(COLLECTION):
        return
    client().create_collection(
        collection_name=COLLECTION,
        vectors_config={"dense": models.VectorParams(size=EMBED_DIM, distance=models.Distance.COSINE)},
        # IDF modifier: Qdrant tracks corpus term frequencies, so BM25 scoring stays correct as documents are added
        sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    # Indexed payload fields can be filtered on cheaply (per document, and text vs table vs figure)
    for field_name in ("document_key", "chunk_type"):
        client().create_payload_index(COLLECTION, field_name, models.PayloadSchemaType.KEYWORD)
    client().update_collection_aliases(
        change_aliases_operations=[
            models.CreateAliasOperation(create_alias=models.CreateAlias(collection_name=COLLECTION, alias_name=ALIAS))
        ]
    )


def existing_ids(document_key: str) -> set[str]:
    """IDs already indexed for this document, so we only embed what's new."""
    ids, offset = set(), None
    while True:
        points, offset = client().scroll(
            COLLECTION,
            scroll_filter=models.Filter(must=[models.FieldCondition(key="document_key", match=models.MatchValue(value=document_key))]),
            limit=1000,
            offset=offset,
            with_payload=False,
            with_vectors=False,
        )
        ids.update(str(p.id) for p in points)
        if offset is None:
            return ids


def upsert(chunks: list[Chunk]) -> int:
    """Embed and store chunks in batches. BM25 vectors are computed by Qdrant from embed_text."""
    for start in range(0, len(chunks), BATCH):
        batch = chunks[start:start + BATCH]
        vectors = embed([c.embed_text for c in batch])
        client().upsert(
            COLLECTION,
            points=[
                models.PointStruct(
                    id=c.id,
                    vector={"dense": v, "bm25": models.Document(text=c.embed_text, model="qdrant/bm25")},
                    payload={**c.payload, "text": c.text},
                )
                for c, v in zip(batch, vectors)
            ],
        )
    return len(chunks)


def delete(ids: Iterable[str]) -> int:
    ids = list(ids)
    if ids:
        client().delete(COLLECTION, points_selector=models.PointIdsList(points=ids))
    return len(ids)


def search(query: str, limit: int = 50, candidates: int = 50, filters: models.Filter | None = None) -> list[models.ScoredPoint]:
    """Hybrid search: dense and BM25 run as prefetches, fused by rank (not score, which isn't comparable)."""
    result = client().query_points(
        ALIAS,
        prefetch=[
            models.Prefetch(query=embed([query], is_query=True)[0], using="dense", limit=candidates, filter=filters),
            models.Prefetch(query=models.Document(text=query, model="qdrant/bm25"), using="bm25", limit=candidates, filter=filters),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=limit,
        with_payload=True,
    )
    return result.points
