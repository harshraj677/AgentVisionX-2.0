"""Phase 9. REAL extraction (pypdf, PDFium, Tesseract) through the upload API; in-memory store and fake embeddings.
OCR accuracy = 1 - (edit distance / ground-truth length) over whitespace-normalised text. The samples are synthetic, clean,
computer-rendered English: they say nothing about photographs, handwriting or other languages."""
import io
import json
import random
import time

import pytest
from PIL import Image, ImageFilter

from app.documents.ocr import TesseractEngine
from tests.doc_fakes import SCOPE_A, FakeEmbedder, InMemoryDocumentStore, make_pdf
from tests.ocr_samples import docx, image_bytes, mixed_pdf, scanned_pdf, text_image

H = {"X-Document-Scope": SCOPE_A}
TRUTH = ["The quarterly maintenance report was filed on 14 March.",
         "Pump 7 showed a pressure drop of 3.5 bar during testing.",
         "Engineers replaced the intake seal and recalibrated the gauge.",
         "Total downtime was 6 hours and 40 minutes."]
OCR_RESULTS: list[dict] = []


def distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def accuracy(truth: str, got: str) -> float:
    truth, got = " ".join(truth.split()), " ".join(got.split())
    return max(0.0, 1 - distance(truth, got) / len(truth))


@pytest.fixture
def client(make_client):
    c = make_client()
    c.app.state.documents.store = InMemoryDocumentStore()
    c.app.state.documents.embedder = FakeEmbedder()
    with c:
        yield c


def upload(client, name, data, **params):
    return client.post("/api/documents", headers=H, params=params, files={"file": (name, io.BytesIO(data))})


def pages_of(client, doc):
    return client.get(f"/api/documents/{doc['id']}/pages", headers=H).json()["pages"]


def sample():
    return text_image(TRUTH, size=(1900, 700), font_size=48)


def degraded(image, factor, blur):
    small = image.resize((image.width // factor, image.height // factor)).resize(image.size)
    return small.filter(ImageFilter.GaussianBlur(blur))


def noisy(image):
    small = image.resize((image.width // 3, image.height // 3)).resize(image.size).filter(ImageFilter.GaussianBlur(1.2))
    rng = random.Random(7)
    pixels = small.load()
    for _ in range(small.width * small.height // 25):
        pixels[rng.randrange(small.width), rng.randrange(small.height)] = rng.randrange(256)
    return small


@pytest.mark.skipif(not TesseractEngine(None, "eng", 90).available, reason="Tesseract not installed")
@pytest.mark.parametrize("cid, label, name, build, minimum", [
    ("DOC-01", "clean PNG", "a.png", lambda: image_bytes(sample()), 0.95),
    ("DOC-02", "JPG", "a.jpg", lambda: image_bytes(sample().convert("RGB"), "JPEG"), 0.95),
    ("DOC-03", "JPEG extension", "a.jpeg", lambda: image_bytes(sample().convert("RGB"), "JPEG"), 0.95),
    ("DOC-04", "WEBP", "a.webp", lambda: image_bytes(sample().convert("RGB"), "WEBP"), 0.95),
    ("DOC-05", "scanned PDF", "a.pdf", lambda: scanned_pdf([sample()]), 0.95),
    ("DOC-06", "rotated 90 degrees", "a.png", lambda: image_bytes(sample().rotate(90, expand=True, fillcolor=255)), 0.90),
    ("DOC-07", "rotated 180 degrees", "a.png", lambda: image_bytes(sample().rotate(180, fillcolor=255)), 0.90),
    ("DOC-08", "skewed 4 degrees", "a.png", lambda: image_bytes(sample().rotate(4, expand=True, fillcolor=255)), 0.90),
    ("DOC-09", "low resolution, blur and noise", "a.png", lambda: image_bytes(noisy(sample())), None),
    ("DOC-15", "quarter resolution, stronger blur", "a.png", lambda: image_bytes(degraded(sample(), 4, 2.5)), None),
    ("DOC-16", "fifth resolution, strong blur", "a.png", lambda: image_bytes(degraded(sample(), 5, 3.5)), None),
    ("DOC-17", "sixth resolution", "a.png", lambda: image_bytes(degraded(sample(), 6, 2.0)), None),
])
def test_ocr_accuracy(client, case, cid, label, name, build, minimum):
    c = case(cid, "OCR", label, f"character accuracy at least {minimum}" if minimum else
             "measurement only (no threshold promised for degraded input); no crash", "upload, read /pages",
             preconditions="Tesseract 5.4.0, English", kind="real local OCR")
    r = upload(client, name, build())
    doc = r.json()
    if r.status_code != 201:
        c.actual({"http": r.status_code, "error": doc["error"]["code"]})
        OCR_RESULTS.append({"id": cid, "label": label, "error": doc["error"]["code"]})
        assert minimum is None and r.status_code < 500
        return
    page = pages_of(client, doc)[0]
    score = round(accuracy("\n".join(TRUTH), page["text"]), 4)
    OCR_RESULTS.append({"id": cid, "label": label, "char_accuracy": score, "ocr_confidence": page["confidence"]})
    c.actual({"char_accuracy": score, "tesseract_confidence": page["confidence"], "method": page["method"]})
    assert minimum is None or score >= minimum


def test_native_formats(client, case):
    c = case("DOC-10", "Documents", "TXT, DOCX with a table, native PDF with 3 pages", "exact text; page numbers 1..3",
             "upload each", kind="real parsing")
    txt = upload(client, "a.txt", "\n".join(TRUTH).encode()).json()
    word = upload(client, "a.docx", docx(TRUTH[:2], table=[["part", "qty"], ["seal", "2"]])).json()
    pdf = upload(client, "a.pdf", make_pdf(TRUTH[:3])).json()
    got = {"txt": accuracy("\n".join(TRUTH), pages_of(client, txt)[0]["text"]),
           "docx": all(w in pages_of(client, word)[0]["text"] for w in ("Pump 7", "seal", "qty")),
           "pdf_pages": [(p["page_number"], p["method"], p["text"] == TRUTH[i]) for i, p in enumerate(pages_of(client, pdf))]}
    c.actual(got)
    assert got["txt"] == 1.0 and got["docx"] and got["pdf_pages"] == [(1, "native", True), (2, "native", True), (3, "native", True)]


def test_mixed_pdf_and_blank_page(client, case):
    c = case("DOC-11", "Documents", "mixed native+scanned PDF; PDF with a blank page", "methods native/ocr; blank marked none",
             "upload", kind="real parsing + OCR")
    mixed = upload(client, "m.pdf", mixed_pdf(TRUTH[0] + " " + TRUTH[1], sample())).json()
    blank = upload(client, "b.pdf", make_pdf([TRUTH[0], ""])).json()
    got = {"mixed": [(p["page_number"], p["method"]) for p in pages_of(client, mixed)],
           "blank": [(p["page_number"], p["method"]) for p in pages_of(client, blank)]}
    c.actual(got)
    assert got == {"mixed": [(1, "native"), (2, "ocr")], "blank": [(1, "native"), (2, "none")]}


def test_blank_image(client, case):
    c = case("DOC-12", "Documents", "completely blank image", "clear 'no text' error, not an empty success", "upload white PNG")
    r = upload(client, "a.png", image_bytes(Image.new("L", (800, 600), 255)))
    c.actual({"http": r.status_code, "body": (r.json().get("error") or {}).get("code") or r.json().get("status")})
    assert r.status_code == 422 or r.json()["status"] == "failed"


def test_large_document(client, case):
    c = case("DOC-13", "Documents", "200-page native PDF; 301-page PDF over the page limit", "first processed; second refused",
             "upload", kind="real parsing")
    started = time.perf_counter()
    ok = upload(client, "big.pdf", make_pdf([f"Page {i} of the large report with enough words." for i in range(200)]))
    seconds = round(time.perf_counter() - started, 2)
    over = upload(client, "over.pdf", make_pdf([f"Page {i} text of the report here." for i in range(301)]))
    c.actual({"pages": ok.json().get("page_count"), "seconds": seconds, "over": [over.status_code, (over.json().get("error") or {}).get("code")]})
    assert ok.status_code == 201 and ok.json()["page_count"] == 200 and over.status_code in (413, 422)


def test_cancel_delete_reupload(client, case):
    c = case("DOC-14", "Documents", "cancel background processing, delete, upload the same file again",
             "cancelled document is not usable; delete gives 404 afterwards; re-upload is ready", "background upload")
    data = scanned_pdf([sample()] * 6)
    doc = upload(client, "s.pdf", data, background=True).json()
    cancelled = client.post(f"/api/documents/{doc['id']}/cancel", headers=H).json()
    time.sleep(1.0)
    after = client.get(f"/api/documents/{doc['id']}", headers=H).json()
    deleted = client.delete(f"/api/documents/{doc['id']}", headers=H).status_code
    gone = client.get(f"/api/documents/{doc['id']}", headers=H).status_code
    again = upload(client, "s.pdf", data).json()
    c.actual({"cancel": [cancelled.get("status"), cancelled.get("stage")], "later": [after["status"], after["usable"]],
              "delete": deleted, "get_after": gone, "reupload": again.get("status")})
    assert not after["usable"] and deleted == 204 and gone == 404 and again["status"] == "ready"


def test_zz_save_ocr_table():
    from conftest import OUT

    (OUT / "ocr_accuracy.json").write_text(json.dumps(OCR_RESULTS, indent=1), encoding="utf-8")
