"""Upload validation and safe text extraction: PDF (native text and OCR per page), DOCX, TXT and images.

Everything happens in memory: the bytes are never written to a path we choose, the client filename is never used as a
path, and nothing in a document is executed (pypdf and PDFium only parse and draw; DOCX XML is read, never run).
Pages are processed one at a time, and a page that fails is reported as failed rather than silently left empty.
"""
import io
import logging
import re
import threading
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Callable
from xml.etree import ElementTree

from app.documents.ocr import Cancelled, OcrError, TesseractEngine

logger = logging.getLogger("agentvision.documents")


class DocumentError(Exception):
    """A user-facing, content-free error (safe to return and log)."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code, self.code, self.message = status_code, code, message


@dataclass(frozen=True)
class Page:
    index: int  # 0-based order within the document
    number: int | None  # 1-based page number; None for TXT and DOCX, which have no fixed pages
    text: str
    method: str = "native"  # native | ocr | none (blank) | failed
    confidence: float | None = None  # OCR only: mean word confidence 0-100
    error_code: str | None = None


@dataclass
class Extraction:
    pages: list[Page]
    info: dict = field(default_factory=dict)  # file metadata and per-method page counts; no document body text


FILE_TYPES = ("pdf", "txt", "docx", "png", "jpg", "webp")
IMAGE_TYPES = ("png", "jpg", "webp")
_EXTENSIONS = {"pdf": "pdf", "txt": "txt", "docx": "docx", "png": "png", "jpg": "jpg", "jpeg": "jpg", "webp": "webp"}
_PIL_FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}
_BINARY_SIGNATURES = (b"%PDF", b"PK\x03\x04", b"MZ", b"\x7fELF", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\xd0\xcf\x11\xe0", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9 ._()\-]+")
SUPPORTED_HINT = "Supported files: PDF, DOCX, TXT, PNG, JPG and WEBP."

_DOCX_MAX_ENTRIES = 3000
_DOCX_MAX_UNCOMPRESSED = 80 * 1024 * 1024
_DOCX_MAX_XML = 20 * 1024 * 1024
_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


def sanitize_filename(raw: str | None, file_type: str) -> str:
    """Display name only (never a path): last path component, safe characters, bounded length, correct extension."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = _SAFE_NAME.sub("_", name).strip(" ._")
    name = re.sub(r"_{2,}", "_", name)
    extensions = "jpg|jpeg" if file_type == "jpg" else file_type
    stem = re.sub(rf"\.({extensions}|pdf|txt)$", "", name, flags=re.IGNORECASE).strip(" ._") or "document"
    return f"{stem[:100]}.{file_type}"


def _unsupported(message: str) -> DocumentError:
    return DocumentError(415, "document_unsupported_type", message)


def detect_type(data: bytes, filename: str | None) -> str:
    """Decides the type from CONTENT, and requires the extension to agree. Anything else is rejected."""
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    kind = _EXTENSIONS.get(ext)
    if kind is None:
        raise _unsupported(SUPPORTED_HINT)
    if not data:
        raise DocumentError(422, "document_empty", "The file is empty.")
    head = data[:1024]
    if kind == "pdf":
        if b"%PDF-" not in head:
            raise _unsupported("The file does not look like a PDF.")
    elif kind == "png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise _unsupported("The file does not look like a PNG image.")
    elif kind == "jpg":
        if not data.startswith(b"\xff\xd8\xff"):
            raise _unsupported("The file does not look like a JPEG image.")
    elif kind == "webp":
        if not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise _unsupported("The file does not look like a WEBP image.")
    elif kind == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise _unsupported("The file does not look like a DOCX document.")
    elif any(data.startswith(sig) for sig in _BINARY_SIGNATURES) or b"\x00" in data[:8192]:
        raise _unsupported("The file does not look like plain text.")
    return kind


def _clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


@dataclass
class Context:
    """Everything an extraction needs besides the bytes. Runs in a worker thread."""

    max_pages: int = 300
    max_chars: int = 300_000
    ocr: TesseractEngine | None = None
    ocr_max_pages: int = 50
    ocr_dpi: int = 200
    ocr_native_min_chars: int = 40  # a page with less native text than this may be a scan
    max_image_pixels: int = 40_000_000
    deadline: float | None = None  # time.monotonic()
    cancel: threading.Event | None = None
    progress: Callable[[str, int, int], None] = lambda stage, done, total: None  # stage: extracting | ocr

    def check(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise DocumentError(422, "document_extraction_timeout", "Extracting text took too long.")


def extract_txt(data: bytes) -> list[Page]:
    # UTF-8 only: UTF-16 "decodes" almost any byte sequence, which would make this validation meaningless.
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DocumentError(422, "document_malformed", "Text files must be UTF-8 encoded.") from None
    controls = sum(1 for c in text[:20000] if ord(c) < 32 and c not in "\n\r\t")
    if controls > max(10, len(text[:20000]) // 50):
        raise _unsupported("The file does not look like plain text.")
    return [Page(0, None, _clean_text(text))]


# ---- PDF ------------------------------------------------------------------------------------------------------

def _pdf_metadata(reader) -> dict:
    out = {}
    try:
        meta = reader.metadata or {}
        for key, name in (("/Title", "title"), ("/Author", "author"), ("/CreationDate", "created")):
            value = meta.get(key)
            if value and (cleaned := _clean_text(str(value))[:200]):
                out[name] = cleaned
    except Exception:
        pass
    return out


def _render(data: bytes, index: int, dpi: int, max_pixels: int):
    """(PIL image of the page with its rotation applied, whether the page holds an embedded picture)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    with _pdfium_lock:
        document = pdfium.PdfDocument(data)
        try:
            page = document[index]
            width, height = page.get_size()  # points
            scale = dpi / 72
            if width * height * scale * scale > max_pixels:
                scale = (max_pixels / max(1.0, width * height)) ** 0.5
            has_image = any(True for _ in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=3))
            image = page.render(scale=scale, grayscale=True).to_pil().copy()
            page.close()
        finally:
            document.close()
    return image, has_image


def _is_blank(image) -> bool:
    return image.convert("L").point(lambda p: 255 if p < 200 else 0).getbbox() is None


def _pdf_page(data: bytes, index: int, native: str, ctx: Context, ocr_used: int) -> tuple[Page, bool]:
    """Decides, for one page, between its text layer and OCR. Returns (page, whether OCR ran)."""
    number = index + 1
    if len(native) >= ctx.ocr_native_min_chars:
        return Page(index, number, native), False
    plain = Page(index, number, native, "native" if native else "none")
    try:
        image, has_image = _render(data, index, ctx.ocr_dpi, ctx.max_image_pixels)
    except Exception as exc:
        logger.info("pdf page render failed: %s", type(exc).__name__)
        return (plain, False) if native else (Page(index, number, "", "failed", error_code="page_unreadable"), False)
    if (native and not has_image) or (not native and _is_blank(image)):
        return plain, False
    failure = None
    if ctx.ocr is None or not ctx.ocr.available:
        failure = "ocr_unavailable"
    elif ocr_used >= ctx.ocr_max_pages:
        failure = "ocr_page_limit"
    if failure:
        return Page(index, number, native, "native" if native else "failed", error_code=failure), False
    ctx.progress("ocr", index, 0)
    try:
        result = ctx.ocr.recognize(image, ctx.cancel)
    except OcrError as exc:
        return Page(index, number, native, "native" if native else "failed", error_code=exc.code), True
    text = _clean_text(result.text)
    if len(text) > len(native):
        return Page(index, number, text, "ocr", result.confidence), True
    return plain, True


def extract_pdf(data: bytes, ctx: Context) -> Extraction:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise DocumentError(422, "document_encrypted", "Password-protected PDFs are not supported.")
        count = len(reader.pages)
    except DocumentError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError) as exc:
        logger.info("pdf open failed: %s", type(exc).__name__)
        raise DocumentError(422, "document_malformed", "The PDF could not be read (it may be damaged).") from None
    if count == 0:
        raise DocumentError(422, "document_malformed", "The PDF has no pages.")
    if count > ctx.max_pages:
        raise DocumentError(413, "document_too_many_pages", f"PDFs are limited to {ctx.max_pages} pages.")
    pages: list[Page] = []
    ocr_used = total_chars = 0
    for i in range(count):
        ctx.check()
        ctx.progress("extracting", i, count)
        try:
            native = _clean_text(reader.pages[i].extract_text() or "")
        except Exception as exc:  # one bad page should not reveal details or kill the rest
            logger.info("pdf page extraction failed: %s", type(exc).__name__)
            native = ""
        page, ran = _pdf_page(data, i, native, ctx, ocr_used)
        ocr_used += ran
        total_chars += len(page.text)
        if total_chars > ctx.max_chars:
            raise _too_long(ctx.max_chars)
        pages.append(page)
    ctx.progress("extracting", count, count)
    return Extraction(pages, _pdf_metadata(reader))


# ---- images ----------------------------------------------------------------------------------------------------

def extract_image(data: bytes, file_type: str, ctx: Context) -> Extraction:
    from PIL import Image

    try:
        image = Image.open(io.BytesIO(data))
        if image.format != _PIL_FORMATS[file_type]:
            raise _unsupported("The image content does not match its extension.")
        width, height = image.size  # from the header: nothing is decoded yet
        if width * height > ctx.max_image_pixels:
            raise DocumentError(413, "document_image_too_large",
                                f"Images are limited to {ctx.max_image_pixels // 1_000_000} megapixels.")
        image.load()
    except DocumentError:
        raise
    except Exception as exc:  # truncated, corrupted or a decompression bomb
        logger.info("image open failed: %s", type(exc).__name__)
        raise DocumentError(422, "document_malformed", "The image could not be read (it may be damaged).") from None
    if ctx.ocr is None or not ctx.ocr.available:
        reason = ctx.ocr.status()[1] if ctx.ocr else "OCR is unavailable."
        raise DocumentError(503, "ocr_unavailable", f"Images need OCR, which is not available. {reason}")
    ctx.check()
    ctx.progress("ocr", 0, 1)
    try:
        result = ctx.ocr.recognize(image, ctx.cancel)
    except OcrError as exc:
        raise DocumentError(422, exc.code, exc.message) from None
    ctx.progress("ocr", 1, 1)
    return Extraction([Page(0, 1, _clean_text(result.text), "ocr", result.confidence)],
                      {"width": width, "height": height})


# ---- DOCX ------------------------------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    with archive.open(name) as handle:
        raw = handle.read(_DOCX_MAX_XML + 1)  # the declared size is not trusted
    if len(raw) > _DOCX_MAX_XML:
        raise DocumentError(413, "document_too_large", "The document expands to too much data.")
    # No DTDs: Word never writes one, and entity expansion is the usual XML bomb.
    head = raw[:4096].replace(b"\x00", b"")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"<!DOCTYPE" in head:
        raise DocumentError(422, "document_malformed", "The document contains unsupported XML.")
    return ElementTree.fromstring(raw)


def _paragraph(node) -> str:
    parts = []
    for child in node.iter():
        if child.tag == f"{_W}t":
            parts.append(child.text or "")
        elif child.tag == f"{_W}tab":
            parts.append(" ")
        elif child.tag in (f"{_W}br", f"{_W}cr"):
            parts.append("\n")
    return "".join(parts)


def _blocks(parent) -> list[str]:
    """Paragraphs and tables in document order; a table row becomes "cell | cell"."""
    out: list[str] = []
    for child in parent:
        if child.tag == f"{_W}p":
            out.append(_paragraph(child))
        elif child.tag == f"{_W}tbl":
            rows = [" | ".join(" ".join(_paragraph(p) for p in cell.iter(f"{_W}p")).strip() for cell in row.findall(f"{_W}tc"))
                    for row in child.findall(f"{_W}tr")]
            out.append("\n".join(rows))
        elif child.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}customXml"):
            out.extend(_blocks(child))
    return out


def extract_docx(data: bytes, ctx: Context) -> Extraction:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > _DOCX_MAX_ENTRIES or sum(e.file_size for e in entries) > _DOCX_MAX_UNCOMPRESSED:
                raise DocumentError(413, "document_too_large", "The document expands to too much data.")
            names = {e.filename for e in entries}
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                raise _unsupported("The file does not look like a DOCX document.")
            ctx.progress("extracting", 0, 1)
            body = _docx_xml(archive, "word/document.xml").find(f"{_W}body")
            text = _clean_text("\n\n".join(b for b in _blocks(body if body is not None else []) if b.strip()))
            info = {}
            if "docProps/core.xml" in names:
                for node in _docx_xml(archive, "docProps/core.xml"):
                    name = {"title": "title", "creator": "author", "created": "created"}.get(node.tag.rsplit("}", 1)[-1])
                    if name and node.text and (value := _clean_text(node.text)[:200]):
                        info[name] = value
    except DocumentError:
        raise
    except Exception as exc:
        logger.info("docx open failed: %s", type(exc).__name__)
        raise DocumentError(422, "document_malformed", "The document could not be read (it may be damaged).") from None
    ctx.progress("extracting", 1, 1)
    return Extraction([Page(0, None, text)], info)


# ---- entry point -----------------------------------------------------------------------------------------------

def _too_long(limit: int) -> DocumentError:
    return DocumentError(413, "document_text_too_long", f"The document has more than {limit} characters of text.")


def summarize_pages(pages: list[Page]) -> dict:
    numbers = lambda wanted: [p.number for p in pages if p.method == wanted and p.number is not None]  # noqa: E731
    return {
        "native_pages": len(numbers("native")),
        "ocr_pages": numbers("ocr"),
        "blank_pages": numbers("none"),
        "failed_pages": [{"page": p.number, "code": p.error_code} for p in pages if p.method == "failed"],
    }


def extract(data: bytes, file_type: str, *, max_pages: int, max_chars: int, min_chars: int,
            context: Context | None = None) -> list[Page]:
    """Pages of the document. See extract_document for the metadata too."""
    ctx = context or Context()
    ctx.max_pages, ctx.max_chars = max_pages, max_chars
    return extract_document(data, file_type, min_chars=min_chars, context=ctx).pages


def extract_document(data: bytes, file_type: str, *, min_chars: int, context: Context) -> Extraction:
    context.check()
    if file_type == "pdf":
        result = extract_pdf(data, context)
    elif file_type == "docx":
        result = extract_docx(data, context)
    elif file_type in IMAGE_TYPES:
        result = extract_image(data, file_type, context)
    else:
        result = Extraction(extract_txt(data))
    total = sum(len(p.text) for p in result.pages)
    if total > context.max_chars:
        raise _too_long(context.max_chars)
    # A photo of a sign or a receipt line is legitimately short; any readable text counts for images.
    if total < (1 if file_type in IMAGE_TYPES else min_chars):
        failed = [p.error_code for p in result.pages if p.method == "failed"]
        if "ocr_unavailable" in failed:
            reason = context.ocr.status()[1] if context.ocr else "OCR is unavailable."
            raise DocumentError(503, "ocr_unavailable", f"This looks like a scanned document and OCR is not available. {reason}")
        if failed:
            raise DocumentError(422, failed[0] or "ocr_failed", "The pages could not be read.")
        raise DocumentError(422, "document_no_text", "No readable text was found in the document.")
    result.info.update(summarize_pages(result.pages))
    return result
