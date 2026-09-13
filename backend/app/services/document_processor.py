import json
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker

from app.core.config import settings
from app.db.vectordb import vector_db

# Chunks are sized in the tokens of the CrossEncoder that re-ranks them (512-token window),
# leaving headroom for the question it's paired with.
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
MAX_CHUNK_TOKENS = 400
# Figures smaller than this on either side (px, after images_scale) are logos, icons and rules.
MIN_IMAGE_SIDE = 100


class DocumentProcessor:
    def __init__(self):
        pipeline_options = PdfPipelineOptions(
            generate_picture_images=True,
            images_scale=2.0,
            # ponytail: Docling's layout model crashes on Apple MPS (float64 tensors), so CPU everywhere;
            # switch to "auto" to use CUDA on a GPU host once MPS is fixed upstream.
            accelerator_options=AcceleratorOptions(device="cpu"),
        )
        self.converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
        )
        self.chunker = HybridChunker(tokenizer=RERANKER_MODEL, max_tokens=MAX_CHUNK_TOKENS)
        self.collection = vector_db.get_collection()

    def process_pdf(self, file_path: str):
        """Parses a PDF with Docling, chunks it along its section structure, and stores text + figures in the Vector DB."""
        path = Path(file_path)
        print(f"Processing document: {path}")
        doc = self.converter.convert(path).document

        # 1. Text: layout-aware chunks that never split mid-section/table, prefixed with their headings.
        # Pages are stored 0-indexed (the index's existing convention); citations add 1 for display.
        texts, text_metadatas = [], []
        for chunk in self.chunker.chunk(doc):
            texts.append(self.chunker.contextualize(chunk))
            page_no = chunk.meta.doc_items[0].prov[0].page_no
            text_metadatas.append({"source": path.name, "page": page_no - 1, "type": "text"})
        text_ids = [f"{path.name}_text_{i}" for i in range(len(texts))]

        # 2. Figures, cropped by Docling's layout model
        image_uris, image_metadatas = [], []
        for i, picture in enumerate(doc.pictures):
            image = picture.get_image(doc)
            if image is None or min(image.size) < MIN_IMAGE_SIDE:
                continue
            page_no = picture.prov[0].page_no
            image_path = settings.images_dir / f"{path.name}_page{page_no - 1}_img{i}.png"
            image.save(image_path)
            image_uris.append(str(image_path))
            image_metadatas.append({"source": path.name, "page": page_no - 1, "type": "image"})
        image_ids = [f"{path.name}_img_{i}" for i in range(len(image_uris))]

        # 3. Insert into Vector Database
        if texts:
            self.collection.add(documents=texts, metadatas=text_metadatas, ids=text_ids)
            print(f"Inserted {len(texts)} text chunks.")

            # Save texts to a global corpus for BM25 (Sparse) Retrieval
            corpus_path = settings.corpus_path
            corpus = []
            if corpus_path.exists():
                try:
                    corpus = json.loads(corpus_path.read_text())
                except json.JSONDecodeError:
                    pass
            corpus.extend({"text": t, "metadata": m} for t, m in zip(texts, text_metadatas))
            corpus_path.write_text(json.dumps(corpus))
            print("Updated BM25 corpus.")

        if image_uris:
            self.collection.add(uris=image_uris, metadatas=image_metadatas, ids=image_ids)
            print(f"Inserted {len(image_uris)} extracted figures.")


document_processor = DocumentProcessor()
