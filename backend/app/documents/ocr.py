"""OCR with the Tesseract executable, run locally. Images go to Tesseract on stdin and text comes back on stdout, so no
temporary files are written and nothing leaves this machine. Tesseract is an external program: installing the Python
requirements does NOT install it (see docs/DOCUMENT_INTELLIGENCE.md)."""
import io
import logging
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("agentvision.ocr")

_WINDOWS_DEFAULTS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)
MAX_SIDE = 4000  # larger images are scaled down before OCR
MIN_SIDE = 1500  # smaller images are scaled up (Tesseract struggles with small glyphs)


class OcrError(Exception):
    """A content-free OCR failure. `code` is safe to store and show."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Cancelled(Exception):
    """The user cancelled processing."""


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float | None  # mean word confidence (0-100) reported by Tesseract
    rotation: int  # degrees the page was turned to read upright
    skew: float  # degrees of deskew applied


class TesseractEngine:
    name = "tesseract"

    def __init__(self, command: str | None, languages: str, page_timeout: float, enabled: bool = True):
        self._configured_command = command
        self.languages = languages
        self.page_timeout = page_timeout
        self.enabled = enabled
        self._status: tuple[str | None, str | None] | None = None  # (command, why unavailable)
        self._lock = threading.Lock()

    def _find(self) -> str | None:
        if self._configured_command:
            found = shutil.which(self._configured_command)
            return found or (self._configured_command if Path(self._configured_command).is_file() else None)
        return shutil.which("tesseract") or next((p for p in _WINDOWS_DEFAULTS if Path(p).is_file()), None)

    def status(self) -> tuple[str | None, str | None]:
        """(command, None) when usable, else (None, reason). Checked once; restart the server after installing."""
        with self._lock:
            if self._status is None:
                self._status = self._probe()
            return self._status

    def _probe(self) -> tuple[str | None, str | None]:
        if not self.enabled:
            return None, "OCR is switched off (OCR_ENABLED=false)."
        command = self._find()
        if not command:
            return None, "The Tesseract program was not found. Install it or set TESSERACT_CMD."
        try:
            done = subprocess.run([command, "--list-langs"], capture_output=True, timeout=20, check=True)
        except (OSError, subprocess.SubprocessError):
            return None, "The Tesseract program could not be started."
        installed = set((done.stdout + done.stderr).decode("utf-8", "replace").split())
        missing = [lang for lang in self.languages.split("+") if lang not in installed]
        if missing:
            return None, f"Tesseract language data is missing for: {', '.join(missing)} (see OCR_LANGUAGES)."
        return command, None

    @property
    def available(self) -> bool:
        return self.status()[0] is not None

    # ---- running tesseract -----------------------------------------------------------------------------------

    def _run(self, args: list[str], png: bytes, cancel: threading.Event | None) -> bytes:
        command, reason = self.status()
        if command is None:
            raise OcrError("ocr_unavailable", reason or "OCR is unavailable.")
        process = subprocess.Popen(
            [command, "stdin", "stdout", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
        deadline = time.monotonic() + self.page_timeout
        data: bytes | None = png
        try:
            while True:
                try:
                    # Never wait past the page limit: a limit shorter than the 0.2 s poll would otherwise be ignored.
                    out, _ = process.communicate(input=data, timeout=max(0.001, min(0.2, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    data = None  # already handed over
                    if cancel is not None and cancel.is_set():
                        raise Cancelled() from None
                    if time.monotonic() > deadline:
                        raise OcrError("ocr_timeout", "OCR took too long on this page.") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode != 0:
            raise OcrError("ocr_failed", "OCR failed on this page.")
        return out

    def recognize(self, image, cancel: threading.Event | None = None) -> OcrResult:
        """`image` is a PIL image. Raises OcrError or Cancelled."""
        if not self.available:
            raise OcrError("ocr_unavailable", self.status()[1] or "OCR is unavailable.")
        prepared = preprocess(image)
        rotation = self._orientation(prepared, cancel)
        if rotation:
            prepared = prepared.rotate(-rotation, expand=True, fillcolor=255)
        skew = estimate_skew(prepared)
        if skew:
            from PIL import Image

            prepared = prepared.rotate(skew, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
        tsv = self._run(["-l", self.languages, "--psm", "3", "--dpi", "300", "tsv"], _png(prepared), cancel)
        text, confidence = parse_tsv(tsv.decode("utf-8", "replace"))
        return OcrResult(text, confidence, rotation, skew)

    def _orientation(self, image, cancel: threading.Event | None) -> int:
        """0/90/180/270 clockwise degrees needed to make the text upright. 0 when Tesseract cannot tell."""
        try:
            out = self._run(["--psm", "0", "--dpi", "300"], _png(image), cancel).decode("utf-8", "replace")
        except OcrError:  # too little text for orientation detection, or no osd data
            return 0
        values = dict(line.split(":", 1) for line in out.splitlines() if ":" in line)
        try:
            rotate = int(float(values.get("Rotate", "0")))
            sure = float(values.get("Orientation confidence", "0"))
        except ValueError:
            return 0
        return rotate % 360 if sure >= 2.0 and rotate % 90 == 0 else 0


def _png(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=1)
    return buffer.getvalue()


def preprocess(image):
    """Upright per EXIF, transparency on white, grayscale, sensible size, stretched contrast, de-speckled if noisy."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps

    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
    gray = image.convert("L")
    longest = max(gray.size)
    scale = MAX_SIDE / longest if longest > MAX_SIDE else min(3.0, MIN_SIDE / longest) if longest < MIN_SIDE else 1.0
    if scale != 1.0:
        gray = gray.resize((max(1, round(gray.width * scale)), max(1, round(gray.height * scale))), Image.Resampling.LANCZOS)
    median = gray.filter(ImageFilter.MedianFilter(3))
    histogram = ImageChops.difference(gray, median).histogram()
    # A median filter also thins strokes, so it is only applied when there is clear salt-and-pepper noise.
    if sum(histogram[96:]) / (gray.width * gray.height) > 0.02:
        gray = median
    # The dark end is barely clipped: on a sparse page the ink can be well under 1% of the pixels.
    return ImageOps.autocontrast(gray, cutoff=(0.02, 0.5))


def estimate_skew(image, limit: float = 8.0, step: float = 0.5) -> float:
    """Small tilt (degrees, as PIL rotate() takes them) that makes text rows sharpest. 0 if nothing is clearly better."""
    import numpy as np
    from PIL import Image

    small = image.copy()
    small.thumbnail((800, 800))
    ink = small.point(lambda p: 255 if p < 128 else 0)
    if not ink.getbbox():
        return 0.0

    def score(angle: float) -> float:
        rows = np.asarray(ink.rotate(angle, resample=Image.Resampling.NEAREST), dtype=np.float64).sum(axis=1)
        return float(np.square(np.diff(rows)).sum())

    base = score(0.0)
    steps = int(limit / step)
    best = max((score(i * step), i * step) for i in range(-steps, steps + 1) if i)
    return best[1] if best[0] > base * 1.15 else 0.0


def parse_tsv(tsv: str) -> tuple[str, float | None]:
    """Words grouped into lines and paragraphs in Tesseract's reading order, plus mean word confidence."""
    paragraphs: dict[tuple, dict[tuple, list[str]]] = {}
    confidences: list[float] = []
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t", 11)
        if len(cells) != 12 or cells[0] != "5" or not cells[11].strip():
            continue
        try:
            confidence = float(cells[10])
        except ValueError:
            continue
        paragraphs.setdefault((cells[1], cells[2], cells[3]), {}).setdefault((cells[4],), []).append(cells[11].strip())
        if confidence >= 0:
            confidences.append(confidence)
    text = "\n\n".join("\n".join(" ".join(words) for words in lines.values()) for lines in paragraphs.values())
    mean = round(sum(confidences) / len(confidences), 1) if confidences else None
    # Pure speckle reads as a few very uncertain symbols: that is "no text", not text.
    if mean is not None and mean < 30 and len(confidences) < 8:
        return "", mean
    return text, mean
