import io
import re
import threading
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .config import Settings
from .store import Store

SUPPORTED = {".pdf", ".pptx", ".docx", ".txt", ".jpg", ".jpeg", ".png"}


class Materials:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.embedding: Any = None
        self.ocr: Any = None
        self.lock = threading.RLock()
        self.embedding_warning = ""

    def encode(self, texts: list[str], query: bool = False) -> list[list[float]] | None:
        if not self.settings.embeddings_enabled:
            return None
        with self.lock:
            try:
                if self.embedding is None:
                    from sentence_transformers import SentenceTransformer

                    self.embedding = SentenceTransformer(
                        "intfloat/multilingual-e5-small", device="cpu"
                    )
                vectors = self.embedding.encode(
                    [("query: " if query else "passage: ") + t for t in texts],
                    normalize_embeddings=True,
                )
                return vectors.tolist()
            except (ImportError, OSError, RuntimeError):
                self.embedding_warning = (
                    "Семантический индекс недоступен; используется текстовый поиск"
                )
                return None

    def image_text(self, image: Image.Image, folder: Path, name: str) -> tuple[str, str]:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2400, 2400))
        path = folder / f"{name}.jpg"
        image.save(path, quality=85)
        if not self.settings.ocr_enabled:
            raise ValueError("Для сканов необходимо включить и установить OCR")
        with self.lock:
            if self.ocr is None:
                from paddleocr import PaddleOCR

                self.ocr = PaddleOCR(
                    lang="ru",
                    device="cpu",
                    enable_mkldnn=False,
                    text_det_limit_type="max",
                    text_det_limit_side_len=960,
                    cpu_threads=2,
                    use_doc_orientation_classify=True,
                    use_doc_unwarping=False,
                    use_textline_orientation=True,
                )
            results = self.ocr.predict(str(path))
            text = "\n".join(t for result in results for t in result.get("rec_texts", []))
        if not text.strip():
            text = "[Текст изображения не распознан; требуется визуальная проверка]"
        return text, str(path.relative_to(self.store.root))

    def extract(self, path: Path) -> list[dict]:
        suffix = path.suffix.lower()
        pages: list[dict] = []
        if suffix in {".docx", ".pptx"}:
            with zipfile.ZipFile(path) as archive:
                if sum(info.file_size for info in archive.infolist()) > 150_000_000:
                    raise ValueError("Слишком большой распакованный документ")
        if suffix == ".txt":
            pages = [{"page": 1, "text": path.read_text(encoding="utf-8-sig")}]
        elif suffix == ".pdf":
            import pypdfium2 as pdfium
            from pypdf import PdfReader

            reader = PdfReader(path)
            if len(reader.pages) > self.settings.max_document_pages:
                raise ValueError("Слишком много страниц")
            with pdfium.PdfDocument(str(path)) as rendered:
                for index, page in enumerate(reader.pages):
                    text = page.extract_text() or ""
                    image_path = ""
                    if len(text.strip()) < 30:
                        bitmap = rendered[index].render(scale=1.5).to_pil()
                        text, image_path = self.image_text(bitmap, path.parent, f"page-{index + 1}")
                    else:
                        image_file = path.parent / f"page-{index + 1}.jpg"
                        bitmap = rendered[index].render(scale=1.2).to_pil().convert("RGB")
                        bitmap.thumbnail((2400, 2400))
                        bitmap.save(image_file, quality=85)
                        image_path = str(image_file.relative_to(self.store.root))
                    pages.append({"page": index + 1, "text": text, "image": image_path})
        elif suffix == ".docx":
            from docx import Document

            doc = Document(str(path))
            text = "\n".join(p.text for p in doc.paragraphs)
            text += "\n" + "\n".join(
                " | ".join(c.text for c in row.cells) for table in doc.tables for row in table.rows
            )
            pages = [{"page": 1, "text": text}]
            for i, rel in enumerate(doc.part.rels.values()):
                if "image" in rel.reltype and not rel.is_external:
                    image = Image.open(io.BytesIO(rel.target_part.blob))
                    extracted, image_path = self.image_text(image, path.parent, f"image-{i}")
                    pages.append({"page": 1, "text": extracted, "image": image_path})
        elif suffix == ".pptx":
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE

            presentation = Presentation(str(path))
            pictures: dict[bytes, tuple[str, str]] = {}
            if len(presentation.slides) > self.settings.max_document_pages:
                raise ValueError("Слишком много слайдов")
            for i, slide in enumerate(presentation.slides, 1):
                texts = []
                for j, shape in enumerate(slide.shapes):
                    if shape.has_text_frame:
                        texts.append(shape.text)
                    if shape.has_table:
                        texts.extend(
                            " | ".join(c.text for c in row.cells) for row in shape.table.rows
                        )
                    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                        blob = shape.image.blob
                        if blob not in pictures:
                            with Image.open(io.BytesIO(blob)) as image:
                                pictures[blob] = self.image_text(
                                    image, path.parent, f"slide-{i}-image-{j}"
                                )
                        text, image_path = pictures[blob]
                        pages.append({"page": i, "text": text, "image": image_path})
                if slide.has_notes_slide:
                    texts.append(slide.notes_slide.notes_text_frame.text)
                pages.append({"page": i, "text": "\n".join(texts)})
        elif suffix in {".png", ".jpg", ".jpeg"}:
            with Image.open(path) as image:
                text, image_path = self.image_text(image, path.parent, "page-1")
            pages = [{"page": 1, "text": text, "image": image_path}]
        else:
            raise ValueError("Неподдерживаемый формат")
        return pages

    def index(self, document: str, path: Path, *, publish_status: bool = True) -> None:
        try:
            pages = self.extract(path)
            chunks = []
            for page in pages:
                text = page["text"].strip()
                for start in range(0, len(text), 1000):
                    chunks.append({**page, "text": text[start : start + 1200]})
            if not chunks:
                raise ValueError("В документе не найден текст")
            if len(chunks) > 5000:
                raise ValueError("Слишком большой текст документа")
            vectors = self.encode([c["text"] for c in chunks])
            if vectors is not None:
                for chunk, vector in zip(chunks, vectors, strict=True):
                    chunk["vector"] = vector
            self.store.add_chunks(document, chunks, publish_ready=publish_status)
        except Exception as exc:
            if not publish_status:
                raise
            # Do not expose paths, document contents or library diagnostics to logs/UI.
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                else f"Ошибка обработки ({type(exc).__name__}); проверьте установку OCR/индекса"
            )
            self.store.execute(
                "UPDATE documents SET status='error',error=? WHERE id=?", (message[:300], document)
            )

    def search(
        self, course: str, query: str, *, lexical_only: bool = False, include_library: bool = False
    ) -> list[dict]:
        import json

        tokens = re.findall(r"\w+", query.lower())[:30]
        if not tokens:
            return []
        match = " OR ".join(f'"{t}"' for t in tokens)
        lexical = self.store.rows(
            """SELECT c.id,c.document_id,c.page,c.text,c.image,d.name,subject.name AS subject
            FROM chunks_fts f JOIN chunks c ON c.id=f.id
            JOIN documents d ON d.id=c.document_id
            JOIN courses subject ON subject.id=d.course_id
            LEFT JOIN library_files l ON l.document_id=d.id
            WHERE chunks_fts MATCH ? AND d.status='ready'
            AND ((d.course_id=? AND l.active IS NULL) OR (l.active=1 AND (d.course_id=? OR ?)))
            ORDER BY rank LIMIT 30""",
            (match, course, course, include_library),
        )
        scores = {row["id"]: 1 / (60 + i) for i, row in enumerate(lexical)}
        if lexical_only:
            unique: dict[tuple[str, int, str], dict] = {}
            for row in lexical:
                unique.setdefault((row["subject"], row["page"], row["text"]), row)
            return self._sources(list(unique.values())[:5])
        rows = self.store.rows(
            """SELECT c.*,d.name FROM chunks c JOIN documents d ON d.id=c.document_id
            LEFT JOIN library_files l ON l.document_id=d.id
            WHERE d.course_id=? AND d.status='ready' AND COALESCE(l.active,1)=1""",
            (course,),
        )
        # Empty stores should not download an embedding model.
        vectors = self.encode([query], query=True) if any(r["vector"] for r in rows) else None
        if vectors is not None:
            semantic = sorted(
                [
                    (float(np.dot(vectors[0], json.loads(r["vector"]))), r["id"])
                    for r in rows
                    if r["vector"]
                ],
                reverse=True,
            )[:30]
            for i, (_, cid) in enumerate(semantic):
                scores[cid] = scores.get(cid, 0) + 1 / (60 + i)
        selected = sorted(
            (r for r in rows if r["id"] in scores), key=lambda r: scores[r["id"]], reverse=True
        )[:5]
        return self._sources(selected)

    @staticmethod
    def _sources(selected: list[dict]) -> list[dict]:
        return [
            {
                "id": r["id"],
                "kind": "material",
                "title": r["name"],
                "subject": r.get("subject", ""),
                "page": r["page"],
                "location": (
                    f"Слайд {r['page']}"
                    if r["name"].lower().endswith(".pptx")
                    else f"Страница {r['page']}"
                    if r["name"].lower().endswith(".pdf")
                    else "Текст/изображение документа"
                ),
                "document_id": r["document_id"],
                "text": r["text"],
                "image": r["image"],
                "url": f"/documents/{r['document_id']}/file",
            }
            for r in selected
        ]
