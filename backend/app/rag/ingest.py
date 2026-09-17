"""Ingestion: PDF -> parsed document (cached) -> chunks -> Qdrant, redoing only what changed.

Four levels of "don't redo work":
  1. same file, same pipeline version  -> skip entirely (milliseconds)
  2. file changed                      -> reuse nothing, but parse is the only expensive step
  3. chunking rules changed            -> re-chunk from the parse cache, embed only new chunk ids
  4. embedding model changed           -> new collection + alias swap (see index.EMBED_TAG)

Chunk ids are uuid5(document_key, text), so an edit to page 40 leaves the other 5,000 chunks untouched.
"""
import hashlib
import re
import uuid
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.types.doc import DoclingDocument

from app.core.config import settings
from app.rag import index
from app.rag.index import Chunk

# Bump when chunking or filtering changes: forces a re-chunk, reusing the parse cache.
PIPELINE_VERSION = 3
# Bump when the Docling options below change: the cache key includes it, so stale parses are never reused.
PARSE_VERSION = 1

# Chunk sizing tokenizer, deliberately NOT settings.EMBED_MODEL: keeping it fixed means every embedding
# candidate sees identical chunks (same ids), so a bake-off compares models, not chunk boundaries.
# 400 tokens fits the smallest candidate window (512).
TOKENIZER = "BAAI/bge-small-en-v1.5"
MAX_CHUNK_TOKENS = 400
MIN_CHUNK_CHARS = 120  # shorter chunks are page furniture, not content

# Sections that scramble in every parser (two-column glossaries) or ask without answering.
# Verified on A&P p.258: Docling and PyMuPDF both return terms and definitions unpaired.
NOISE_HEADINGS = re.compile(
    r"^(key terms|chapter review|review questions|critical thinking questions|interactive link questions"
    r"|glossary|index|references|resources|further reading|table of contents)\b",
    re.IGNORECASE,
)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def parse(path: Path, sha: str) -> DoclingDocument:
    """Docling parse, cached by file hash. Parsing dominates ingestion time, so it happens once per file version."""
    cached = settings.parsed_dir / f"{sha}-p{PARSE_VERSION}.json"
    if cached.exists():
        return DoclingDocument.load_from_json(cached)

    options = PdfPipelineOptions(
        do_ocr=False,  # born-digital textbooks; OCR is ~60% of CPU time in Docling's own benchmarks
        do_table_structure=True,  # dosage and lab-value tables matter
        generate_picture_images=True,  # figures are extracted in Phase 3
        images_scale=2.0,
        accelerator_options=AcceleratorOptions(device="cpu"),  # Docling's layout model crashes on Apple MPS
    )
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    doc = converter.convert(path).document
    settings.parsed_dir.mkdir(parents=True, exist_ok=True)
    doc.save_as_json(cached)
    return doc


def build_chunks(doc: DoclingDocument, document_key: str, source: str) -> list[Chunk]:
    """Structure-aware chunks: never split a table or a section mid-way, and carry the heading path."""
    chunker = HybridChunker(tokenizer=TOKENIZER, max_tokens=MAX_CHUNK_TOKENS)
    chunks = []
    for chunk in chunker.chunk(doc):
        headings = chunk.meta.headings or []
        if any(NOISE_HEADINGS.match(h.strip()) for h in headings):
            continue
        text = chunk.text.strip()
        if len(text) < MIN_CHUNK_CHARS:
            continue

        # Page range from every item in the chunk, not just the first one
        pages = [prov.page_no for item in chunk.meta.doc_items for prov in item.prov]
        embed_text = chunker.contextualize(chunk)  # heading path + text: what gets embedded and keyword-indexed

        chunks.append(Chunk(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document_key}:{text}")),
            text=text,
            embed_text=embed_text,
            payload={
                "document_key": document_key,
                "source": source,
                "page_start": min(pages) if pages else None,  # 1-indexed, as PDF viewers and citations show it
                "page_end": max(pages) if pages else None,
                "section_path": " > ".join(headings),
                "chunk_type": "text",
            },
        ))
    return chunks


def ingest_file(path: Path, force: bool = False) -> dict:
    """Index one PDF. Returns a summary of what actually ran."""
    from app.db.database import SessionLocal
    from app.models.document import Document

    path = Path(path)
    document_key = path.name  # logical identity: a new edition of the same file replaces the old chunks
    sha = file_sha256(path)
    index.ensure_collection()

    db = SessionLocal()
    try:
        record = db.get(Document, document_key) or Document(document_key=document_key)
        unchanged = record.content_sha256 == sha and record.pipeline_version == PIPELINE_VERSION
        if unchanged and record.status == "indexed" and not force:
            return {"document": document_key, "status": "skipped"}

        record.filename, record.content_sha256, record.pipeline_version = path.name, sha, PIPELINE_VERSION
        record.status, record.error = "parsing", None
        db.merge(record)
        db.commit()

        doc = parse(path, sha)
        chunks = build_chunks(doc, document_key, path.name)

        # Only embed ids that aren't indexed yet; drop ids that no longer exist
        old_ids = index.existing_ids(document_key)
        new_chunks = [c for c in chunks if c.id not in old_ids]
        stale_ids = old_ids - {c.id for c in chunks}

        record.status = "indexing"
        db.merge(record)
        db.commit()

        index.upsert(new_chunks)  # add before delete: a crash leaves duplicates, never a gap
        index.delete(stale_ids)

        record.status = "indexed"
        record.page_count = doc.num_pages()
        record.chunk_count = len(chunks)
        db.merge(record)
        db.commit()
        return {"document": document_key, "status": "indexed", "pages": record.page_count,
                "chunks": len(chunks), "embedded": len(new_chunks), "deleted": len(stale_ids)}
    except Exception as exc:
        db.rollback()
        record = db.get(Document, document_key)
        if record:
            record.status, record.error = "failed", str(exc)[:500]
            db.commit()
        raise
    finally:
        db.close()
