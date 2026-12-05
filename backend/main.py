
import base64
import hashlib
import io
import json
import os
import queue
import re
import asyncio
from pathlib import Path

import fitz
import pytesseract
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps
from starlette.responses import StreamingResponse

app = FastAPI(title="CertiGuard AI")

# ---------------------------------------------------------------------------
# Tesseract OCR path – override with TESSERACT_CMD environment variable
# if the executable lives somewhere other than the default Windows location.
# ---------------------------------------------------------------------------
import shutil

_tesseract_default = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

pytesseract.pytesseract.tesseract_cmd = (
    os.environ.get("TESSERACT_CMD")
    or shutil.which("tesseract")
    or _tesseract_default
)

# ---------------------------------------------------------------------------
# CORS – allow the Vite dev server (port 5173) to reach FastAPI
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Upload directory
# ---------------------------------------------------------------------------
UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

# Allowed file extensions
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


# ===========================================================================
# Module 4 – Double SHA-256 hash
# ===========================================================================
def double_sha256(data: bytes) -> str:
    """Return the double SHA-256 hex digest (64 hex characters) of *data*."""
    first_pass = hashlib.sha256(data).digest()
    second_pass = hashlib.sha256(first_pass).hexdigest()
    return second_pass


# ===========================================================================
# Module 3 – Image pre-processing for scanned images
# ===========================================================================
def preprocess_image(image: Image.Image, on_progress=None) -> Image.Image:
    """
    Apply grayscale conversion, median-filter noise removal, contrast
    enhancement, resizing and edge detection before OCR.
    """
    if on_progress:
        on_progress("Grayscale Conversion", "processing")
    image = image.convert("L")
    if on_progress:
        on_progress("Grayscale Conversion", "complete")

    if on_progress:
        on_progress("Noise Removal", "processing")
    image = image.filter(ImageFilter.MedianFilter(size=3))
    if on_progress:
        on_progress("Noise Removal", "complete")

    if on_progress:
        on_progress("Contrast Enhancement", "processing")
    image = ImageEnhance.Contrast(image).enhance(2.0)
    if on_progress:
        on_progress("Contrast Enhancement", "complete")

    if on_progress:
        on_progress("Image Resizing", "processing")
    scale = min(2.0, 4000 / max(image.size))
    if scale != 1.0:
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
    if on_progress:
        on_progress("Image Resizing", "complete")

    if on_progress:
        on_progress("Edge Detection", "processing")
    edges = image.filter(ImageFilter.FIND_EDGES)
    image = ImageChops.subtract(image, edges)
    if on_progress:
        on_progress("Edge Detection", "complete")
    return image


def image_preview_data_url(image: Image.Image) -> str:
    """Encode a bounded JPEG preview for display without changing OCR input."""
    preview = image.copy()
    preview.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    preview.save(buffer, format="JPEG", quality=78, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def analyze_image_for_forgery(image: Image.Image) -> dict:
    """Create an ELA heatmap as an indicative, non-conclusive forensic baseline."""
    original = ImageOps.exif_transpose(image).convert("RGB")
    original.thumbnail((1280, 1280), Image.Resampling.LANCZOS)

    recompressed_buffer = io.BytesIO()
    original.save(recompressed_buffer, format="JPEG", quality=90)
    recompressed_buffer.seek(0)
    recompressed = Image.open(recompressed_buffer).convert("RGB")

    difference = ImageChops.difference(original, recompressed).convert("L")
    histogram = difference.histogram()
    percentile_target = original.width * original.height * 0.99
    cumulative = 0
    scale = 1
    for level, count in enumerate(histogram):
        cumulative += count
        if cumulative >= percentile_target:
            scale = max(level, 1)
            break

    amplified = difference.point(lambda value: min(255, round(value * 255 / scale)))
    heatmap = ImageOps.colorize(
        amplified,
        black="#10162f",
        mid="#ffd166",
        white="#ff3b30",
    )
    return {
        "original_image": image_preview_data_url(original),
        "heatmap": image_preview_data_url(heatmap),
        "method": "JPEG recompression error analysis (ELA, quality 90)",
        "notice": (
            "Highlighted differences are only areas for review, not proof of "
            "forgery. Resizing, editing, image format, and normal compression "
            "can also create differences. This baseline is not a trained AI model."
        ),
    }


# ===========================================================================
# Module 2 – OCR text extraction
# ===========================================================================
def read_certificate(data: bytes, extension: str, on_progress=None, on_preview=None) -> str:
    """Extract text from a PDF (digital or scanned) or an image file."""
    extracted_text = ""
    preview_created = False

    if extension == ".pdf":
        with fitz.open(stream=data, filetype="pdf") as pdf:
            for page in pdf:
                # Try embedded text first (digital PDF)
                page_text = page.get_text().strip()

                if len(page_text) < 20:
                    # Scanned PDF page – render at 2× resolution then OCR
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    raw_image = Image.open(io.BytesIO(pix.tobytes("png")))
                    processed = preprocess_image(raw_image, on_progress)
                    if on_preview and not preview_created:
                        on_preview(processed)
                        preview_created = True
                    page_text = pytesseract.image_to_string(processed, lang="eng")
                elif on_progress:
                    on_progress("Image preprocessing", "skipped")

                extracted_text += page_text + "\n"
    else:
        # Image file – always pre-process before OCR
        raw_image = Image.open(io.BytesIO(data)).convert("RGB")
        processed = preprocess_image(raw_image, on_progress)
        if on_preview:
            on_preview(processed)
        extracted_text = pytesseract.image_to_string(processed, lang="eng")

    return extracted_text.strip()


# ---------------------------------------------------------------------------
# Field extraction helpers
# ---------------------------------------------------------------------------
def find_field(text: str, labels: str) -> str:
    """Search *text* for any of the pipe-separated *labels* and return the value."""
    pattern = rf"(?im)^\s*(?:{labels})\s*[:\-]\s*(.+?)\s*$"
    match = re.search(pattern, text)
    return match.group(1).strip() if match else "Not detected"


def extract_fields(text: str) -> dict:
    return {
        "student_name": find_field(
            text, r"student\s*name|candidate\s*name|name"
        ),
        "register_number": find_field(
            text, r"register\s*(?:number|no\.?)|reg\.?\s*no\.?"
        ),
        "institution": find_field(
            text, r"institution|college|university"
        ),
        "course": find_field(
            text, r"course|programme|program"
        ),
        "marks": find_field(
            text, r"total\s*marks|marks\s*obtained|marks"
        ),
        "date_of_issue": find_field(
            text, r"date\s*of\s*issue|issue\s*date|date"
        ),
    }


# ===========================================================================
# Routes
# ===========================================================================
@app.get("/")
def home():
    return {"message": "CertiGuard AI Backend is Running"}


# Module 1 + 2 + 3 + 4: Upload, pre-process, OCR, hash
@app.post("/upload-certificate")
async def upload_certificate(
    request: Request,
    certificate: UploadFile = File(...),
):
    filename = Path(certificate.filename or "").name
    extension = Path(filename).suffix.lower()

    # --- Validate file type ---
    if not filename or extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF, JPG, JPEG and PNG files are allowed.",
        )

    data = await certificate.read()

    # --- Validate file is not empty ---
    if not data:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    # --- Validate file size ---
    if len(data) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="File size must not exceed 10 MB.",
        )

    # --- Module 4: Generate Double SHA-256 hash from original bytes ---
    cert_hash = double_sha256(data)

    # --- Save uploaded certificate locally (no external service) ---
    file_path = UPLOAD_DIR / filename
    file_path.write_bytes(data)

    if "text/event-stream" in request.headers.get("accept", ""):
        progress_queue = queue.Queue()
        processed_previews = []

        def extract_with_progress():
            try:
                extracted_text = read_certificate(
                    data,
                    extension,
                    lambda technique, status: progress_queue.put(
                        {"technique": technique, "status": status}
                    ),
                    lambda image: processed_previews.append(
                        image_preview_data_url(image)
                    ),
                )
                progress_queue.put({"type": "forgery", "status": "processing"})
                if extension == ".pdf":
                    with fitz.open(stream=data, filetype="pdf") as pdf:
                        pix = pdf[0].get_pixmap(
                            matrix=fitz.Matrix(1.5, 1.5),
                            alpha=False,
                        )
                        forensic_image = Image.open(io.BytesIO(pix.tobytes("png")))
                else:
                    forensic_image = Image.open(io.BytesIO(data))

                forgery_analysis = analyze_image_for_forgery(forensic_image)
                progress_queue.put({"type": "forgery", "status": "complete"})
                return extracted_text, forgery_analysis
            finally:
                progress_queue.put(None)

        async def event_stream():
            worker = asyncio.create_task(asyncio.to_thread(extract_with_progress))
            while True:
                progress = await asyncio.to_thread(progress_queue.get)
                if progress is None:
                    break
                yield f"event: progress\ndata: {json.dumps(progress)}\n\n"

            try:
                extracted_text, forgery_analysis = await worker
            except Exception:
                yield (
                    "event: error\ndata: "
                    + json.dumps({
                        "detail": (
                            "Certificate was uploaded, but text extraction failed. "
                            "Check the file and Tesseract installation."
                        )
                    })
                    + "\n\n"
                )
                return

            result = {
                "status": "success",
                "message": "Certificate uploaded and processed successfully.",
                "filename": filename,
                "certificate_hash": cert_hash,
                "extracted_details": extract_fields(extracted_text),
                "extracted_text": extracted_text,
            }
            if processed_previews:
                result["processed_image"] = processed_previews[0]
            result["forgery_analysis"] = forgery_analysis
            yield f"event: result\ndata: {json.dumps(result)}\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    # --- Module 2 + 3: Extract text (with preprocessing) ---
    processed_previews = []
    try:
        extracted_text = read_certificate(
            data,
            extension,
            on_preview=lambda image: processed_previews.append(
                image_preview_data_url(image)
            ),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                "Certificate was uploaded, but text extraction failed. "
                "Check the file and Tesseract installation."
            ),
        ) from exc

    result = {
        "status": "success",
        "message": "Certificate uploaded and processed successfully.",
        "filename": filename,
        "certificate_hash": cert_hash,
        "extracted_details": extract_fields(extracted_text),
        "extracted_text": extracted_text,
    }
    if processed_previews:
        result["processed_image"] = processed_previews[0]
    if extension == ".pdf":
        with fitz.open(stream=data, filetype="pdf") as pdf:
            pix = pdf[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            forensic_image = Image.open(io.BytesIO(pix.tobytes("png")))
    else:
        forensic_image = Image.open(io.BytesIO(data))
    result["forgery_analysis"] = analyze_image_for_forgery(forensic_image)
    return result
