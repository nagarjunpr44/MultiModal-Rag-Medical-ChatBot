"""Ingest PDFs into the search index (Roadmap Phase 1).

Run from backend/:
  .venv/bin/python -m scripts.ingest_data                 # every PDF in data/raw, skipping unchanged ones
  .venv/bin/python -m scripts.ingest_data --file x.pdf    # one file
  .venv/bin/python -m scripts.ingest_data --force         # re-chunk and re-embed even if unchanged
  .venv/bin/python -m scripts.ingest_data --status        # what's indexed right now
"""
import argparse
import time
from pathlib import Path

from app.core.config import settings
from app.db.database import Base, SessionLocal, engine
from app.models.document import Document
from app.rag.ingest import ingest_file


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", type=Path, help="a single PDF (default: every PDF in data/raw)")
    ap.add_argument("--force", action="store_true", help="re-run even if the file and pipeline are unchanged")
    ap.add_argument("--status", action="store_true", help="print the registry and exit")
    args = ap.parse_args()

    Base.metadata.create_all(bind=engine)

    if args.status:
        db = SessionLocal()
        for d in db.query(Document).all():
            print(f"{d.document_key:<40} {d.status:<10} pipeline v{d.pipeline_version} "
                  f"{d.page_count or '?'} pages, {d.chunk_count or 0} chunks  {d.error or ''}")
        db.close()
        return

    files = [args.file] if args.file else sorted(settings.raw_dir.glob("*.pdf"))
    for path in files:
        start = time.time()
        try:
            result = ingest_file(path, force=args.force)
            print(f"{result} in {time.time() - start:.1f}s")
        except Exception as exc:
            print(f"FAILED {path.name}: {exc}")


if __name__ == "__main__":
    main()
