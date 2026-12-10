"""REAL OCR: these run the installed Tesseract program on generated images and PDFs. Nothing is mocked. They are skipped
(and say so) on a machine without Tesseract."""
import threading
from pathlib import Path

import pytest

from app.documents.files import Context, DocumentError, detect_type, extract_document
from app.documents.ocr import Cancelled, TesseractEngine
from tests.doc_fakes import make_pdf
from tests.ocr_samples import image_bytes, mixed_pdf, scanned_pdf, text_image

ENGINE = TesseractEngine(None, "eng", 90)
pytestmark = pytest.mark.skipif(not ENGINE.available, reason=f"real OCR unavailable: {ENGINE.status()[1]}")

LINES = ["Quarterly maintenance report", "The northern turbine passed inspection.",
         "Total repair cost was 4820 rupees.", "Next visit is planned for March."]


def read(data: bytes, kind: str, **kw):
    return extract_document(data, kind, min_chars=1, context=Context(ocr=ENGINE, **kw))


def has(text: str, *words: str) -> bool:
    flat = " ".join(text.lower().split())
    return all(w.lower() in flat for w in words)


@pytest.mark.parametrize("fmt, kind", [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_image_text_is_extracted(fmt, kind):
    data = image_bytes(text_image(LINES), fmt)
    assert detect_type(data, f"scan.{kind}") == kind
    result = read(data, kind)
    page = result.pages[0]
    assert page.method == "ocr" and page.number == 1 and page.confidence > 70
    assert has(page.text, "northern turbine", "4820", "March")
    assert page.text.lower().index("quarterly") < page.text.lower().index("march")  # reading order


def test_scanned_pdf_is_read_page_by_page():
    data = scanned_pdf([text_image(["Alpha section", "The warehouse holds 300 pallets."]),
                        text_image(["Beta section", "Delivery happens every Tuesday."])])
    pages = read(data, "pdf").pages
    assert [(p.number, p.method) for p in pages] == [(1, "ocr"), (2, "ocr")]
    assert has(pages[0].text, "300 pallets") and has(pages[1].text, "every Tuesday")


def test_mixed_pdf_uses_native_text_and_ocr_per_page():
    data = mixed_pdf("This first page has a real text layer about the annual budget.",
                     text_image(["Signed annexure", "Approved amount is 9750 dollars."]))
    result = read(data, "pdf")
    assert [p.method for p in result.pages] == ["native", "ocr"]
    assert has(result.pages[0].text, "annual budget") and has(result.pages[1].text, "9750")
    assert result.info["ocr_pages"] == [2] and result.info["native_pages"] == 1


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_rotated_scans_are_turned_upright(turn):
    lines = ["Equipment handover checklist", "The generator serial number was verified.",
             "Fuel level and oil pressure were recorded.", "Both technicians signed the document."]
    data = scanned_pdf([text_image(lines).rotate(turn, expand=True, fillcolor=255)])
    page = read(data, "pdf").pages[0]
    assert page.method == "ocr" and has(page.text, "generator serial number", "technicians signed")


def test_tilted_low_contrast_noisy_photo_is_read():
    import random

    image = text_image(LINES).point(lambda p: 205 if p > 128 else 90).rotate(4, expand=True, fillcolor=205)
    random.seed(1)
    for _ in range(int(image.width * image.height * 0.01)):
        image.putpixel((random.randrange(image.width), random.randrange(image.height)), random.choice((0, 255)))
    page = read(image_bytes(image), "png").pages[0]
    assert has(page.text, "northern turbine", "inspection")


def test_a_single_line_on_a_mostly_empty_page_is_read():
    # Regression: contrast stretching used to clip away ink covering less than 1% of the page.
    for data, kind in ((scanned_pdf([text_image(["Page one of the scanned minutes."])]), "pdf"),
                       (image_bytes(text_image(["Room 214"], size=(2000, 1600))), "png")):
        page = read(data, kind).pages[0]
        assert page.method == "ocr" and (has(page.text, "scanned minutes") or has(page.text, "214")), page


def test_blank_scan_is_reported_not_returned_empty():
    with pytest.raises(DocumentError) as e:
        read(scanned_pdf([text_image([])]), "pdf")
    assert e.value.code == "document_no_text"


def test_partial_failure_keeps_good_pages_and_names_the_bad_one():
    data = mixed_pdf("This first page has a real text layer about the annual budget.", text_image(["Unreadable here"]))
    result = read(data, "pdf", ocr_max_pages=0)  # the OCR page limit stops page 2
    assert [p.method for p in result.pages] == ["native", "failed"]
    assert result.info["failed_pages"] == [{"page": 2, "code": "ocr_page_limit"}]


def test_page_timeout_is_a_page_failure():
    slow = TesseractEngine(None, "eng", 0.001)
    data = mixed_pdf("This first page has a real text layer about the annual budget.", text_image(LINES))
    result = extract_document(data, "pdf", min_chars=1, context=Context(ocr=slow))
    assert result.pages[1].method == "failed" and result.pages[1].error_code == "ocr_timeout"


def test_cancellation_stops_a_running_ocr_process():
    cancel = threading.Event()
    threading.Timer(0.05, cancel.set).start()
    with pytest.raises(Cancelled):
        read(scanned_pdf([text_image(LINES)] * 20), "pdf", cancel=cancel)


@pytest.mark.parametrize("engine", [TesseractEngine("C:/nowhere/tesseract.exe", "eng", 5), TesseractEngine(None, "eng", 5, enabled=False),
                                    TesseractEngine(None, "zzz", 5)])
def test_unavailable_ocr_is_a_clear_error_never_empty_text(engine):
    for data, kind in ((image_bytes(text_image(LINES)), "png"), (scanned_pdf([text_image(LINES)]), "pdf")):
        with pytest.raises(DocumentError) as e:
            extract_document(data, kind, min_chars=1, context=Context(ocr=engine))
        assert e.value.code == "ocr_unavailable" and e.value.status_code == 503
    # a normal PDF still works without OCR
    ok = extract_document(make_pdf(["Plain text pages never need the OCR engine at all."]), "pdf", min_chars=1,
                          context=Context(ocr=engine))
    assert ok.pages[0].method == "native"


def test_ocr_leaves_no_files_behind(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    read(scanned_pdf([text_image(LINES)]), "pdf")
    assert list(Path(tmp_path).iterdir()) == []
