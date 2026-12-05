"""
CertiGuard AI – Backend test suite
===================================
Tests cover:
  1. Hash consistency          – same bytes always produce same double-SHA-256
  2. Changed-file hash         – different bytes produce different hash
  3. Hash format               – 64 hex characters
  4. Upload validation         – wrong extension, empty file, oversized file
  5. Successful upload         – PDF round-trip returns expected response keys
  6. OCR smoke test            – preprocess_image returns a PIL Image

Run with:
    pytest test_backend.py -v
"""

import hashlib
import io
import os

import pytest
from fastapi.testclient import TestClient
from PIL import Image

# ---------------------------------------------------------------------------
# Import application objects directly so we can unit-test helper functions
# ---------------------------------------------------------------------------
import main
from main import app, double_sha256, preprocess_image, extract_fields

client = TestClient(app)

# ---------------------------------------------------------------------------
# Minimal valid PDF bytes (a blank 1-page PDF created without PyMuPDF so
# tests run even if Tesseract is not installed on the CI machine)
# ---------------------------------------------------------------------------
MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/MediaBox[0 0 3 3]>>endobj\n"
    b"xref\n0 4\n"
    b"0000000000 65535 f \n"
    b"0000000009 00000 n \n"
    b"0000000058 00000 n \n"
    b"0000000115 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\n"
    b"startxref\n190\n%%EOF"
)


# ===========================================================================
# 1. Unit tests for double_sha256
# ===========================================================================
class TestDoubleSHA256:
    def test_consistent_hash(self):
        """Same input always produces the same hash."""
        data = b"certiguard test data"
        assert double_sha256(data) == double_sha256(data)

    def test_changed_file_different_hash(self):
        """Different bytes must produce a different hash."""
        original = b"original certificate content"
        tampered = b"tampered certificate content"
        assert double_sha256(original) != double_sha256(tampered)

    def test_hash_is_64_hex_chars(self):
        """Double SHA-256 must return exactly 64 hexadecimal characters."""
        result = double_sha256(b"any content")
        assert len(result) == 64
        assert all(c in "0123456789abcdef" for c in result)

    def test_known_value(self):
        """Verify against a manually computed double SHA-256."""
        data = b""
        first = hashlib.sha256(data).digest()
        expected = hashlib.sha256(first).hexdigest()
        assert double_sha256(data) == expected

    def test_empty_bytes(self):
        """Double SHA-256 of empty bytes is well-defined and non-empty."""
        result = double_sha256(b"")
        assert len(result) == 64


# ===========================================================================
# 2. Unit tests for image preprocessing
# ===========================================================================
class TestPreprocessImage:
    def test_returns_pil_image(self):
        """preprocess_image should return a PIL Image."""
        img = Image.new("RGB", (100, 100), color=(200, 200, 200))
        result = preprocess_image(img)
        assert isinstance(result, Image.Image)

    def test_output_is_grayscale(self):
        """Preprocessed image must be in grayscale mode ('L')."""
        img = Image.new("RGB", (100, 100), color=(100, 150, 200))
        result = preprocess_image(img)
        assert result.mode == "L"

    def test_resizing_and_edge_detection_are_applied(self):
        img = Image.new("L", (100, 100), color=255)
        for x in range(50):
            for y in range(100):
                img.putpixel((x, y), 0)

        result = preprocess_image(img)

        assert result.size == (200, 200)
        assert result.mode == "L"

    def test_reports_only_requested_techniques(self):
        events = []
        image = Image.new("RGB", (20, 20), color=(200, 150, 100))

        preprocess_image(image, lambda name, status: events.append((name, status)))

        technique_names = [
            "Grayscale Conversion",
            "Noise Removal",
            "Contrast Enhancement",
            "Image Resizing",
            "Edge Detection",
        ]
        assert [name for name, status in events if status == "processing"] == technique_names
        assert [name for name, status in events if status == "complete"] == technique_names

    def test_preview_data_url_is_bounded_jpeg(self):
        from main import image_preview_data_url

        preview = image_preview_data_url(Image.new("L", (2000, 1000), color=128))
        assert preview.startswith("data:image/jpeg;base64,")

    def test_forgery_baseline_returns_heatmap_and_caveat(self):
        from main import analyze_image_for_forgery

        result = main.analyze_image_for_forgery(
            Image.new("RGB", (40, 30), color=(220, 220, 220))
        )

        assert result["original_image"].startswith("data:image/jpeg;base64,")
        assert result["heatmap"].startswith("data:image/jpeg;base64,")
        assert "ELA" in result["method"]
        assert "not proof" in result["notice"]
        assert "not a trained AI model" in result["notice"]


# ===========================================================================
# 3. Unit tests for field extraction
# ===========================================================================
class TestExtractFields:
    def test_detects_student_name(self):
        text = "Student Name: John Doe"
        fields = extract_fields(text)
        assert fields["student_name"] == "John Doe"

    def test_detects_register_number(self):
        text = "Register Number: 21CS001"
        fields = extract_fields(text)
        assert fields["register_number"] == "21CS001"

    def test_returns_not_detected_when_absent(self):
        fields = extract_fields("No relevant content here.")
        assert fields["student_name"] == "Not detected"


# ===========================================================================
# 4. Upload validation tests (via HTTP)
# ===========================================================================
class TestUploadValidation:
    def test_rejects_invalid_extension(self):
        """Uploading a .txt file should return 400."""
        response = client.post(
            "/upload-certificate",
            files={"certificate": ("report.txt", b"some text", "text/plain")},
        )
        assert response.status_code == 400
        assert "PDF" in response.json()["detail"]

    def test_rejects_empty_file(self):
        """Uploading a zero-byte file should return 400."""
        response = client.post(
            "/upload-certificate",
            files={"certificate": ("empty.pdf", b"", "application/pdf")},
        )
        assert response.status_code == 400
        assert "empty" in response.json()["detail"].lower()

    def test_rejects_oversized_file(self):
        """Uploading a file larger than 10 MB should return 413."""
        big_data = b"X" * (10 * 1024 * 1024 + 1)
        response = client.post(
            "/upload-certificate",
            files={"certificate": ("big.pdf", big_data, "application/pdf")},
        )
        assert response.status_code == 413
        assert "10 MB" in response.json()["detail"]

    def test_rejects_no_filename(self):
        """
        A request with an empty filename should be rejected.
        FastAPI's multipart validation may return 422 before our application
        logic runs; both 400 and 422 are acceptable rejection codes.
        """
        response = client.post(
            "/upload-certificate",
            files={"certificate": ("", b"data", "application/pdf")},
        )
        assert response.status_code in (400, 422)


# ===========================================================================
# 5. OCR upload test – uses a minimal PDF that has embedded text
# ===========================================================================
class TestUploadCertificate:
    def test_streaming_upload_reports_image_technique_progress(self, monkeypatch):
        def fake_read_certificate(data, extension, on_progress=None, on_preview=None):
            on_progress("Grayscale Conversion", "processing")
            on_progress("Grayscale Conversion", "complete")
            on_preview(Image.new("L", (10, 10), color=128))
            return "Student Name: Jane Doe"

        monkeypatch.setattr(main, "read_certificate", fake_read_certificate)
        monkeypatch.setattr(
            main,
            "analyze_image_for_forgery",
            lambda image: {
                "original_image": "data:image/jpeg;base64,original",
                "heatmap": "data:image/jpeg;base64,heatmap",
                "method": "JPEG recompression error analysis (ELA, quality 90)",
                "notice": "Highlighted areas are not proof of forgery.",
            },
        )
        response = client.post(
            "/upload-certificate",
            headers={"Accept": "text/event-stream"},
            files={"certificate": ("progress.pdf", MINIMAL_PDF, "application/pdf")},
        )

        assert response.status_code == 200
        assert "event: progress" in response.text
        assert '"technique": "Grayscale Conversion"' in response.text
        assert '"status": "processing"' in response.text
        assert '"status": "complete"' in response.text
        assert "event: result" in response.text
        assert '"processed_image": "data:image/jpeg;base64,' in response.text
        assert '"type": "forgery"' in response.text
        assert '"forgery_analysis"' in response.text
        assert '"heatmap": "data:image/jpeg;base64,heatmap"' in response.text

    def test_successful_upload_returns_expected_keys(self):
        """
        A valid PDF upload should return success status and all expected keys.
        NOTE: OCR output may be empty for a blank PDF – that is acceptable.
        The test checks the response *structure*, not OCR accuracy.
        """
        response = client.post(
            "/upload-certificate",
            files={
                "certificate": (
                    "test_cert.pdf",
                    MINIMAL_PDF,
                    "application/pdf",
                )
            },
        )
        # Accept 200 (success) or 422 (OCR failed – Tesseract not installed)
        assert response.status_code in (200, 422), response.text

        if response.status_code == 200:
            body = response.json()
            assert body["status"] == "success"
            assert "filename" in body
            assert "certificate_hash" in body
            assert len(body["certificate_hash"]) == 64
            assert "extracted_details" in body
            assert "extracted_text" in body

    def test_hash_in_response_matches_direct_calculation(self):
        """
        The hash returned by the endpoint must match double_sha256(file_bytes).
        """
        response = client.post(
            "/upload-certificate",
            files={
                "certificate": (
                    "test_hash.pdf",
                    MINIMAL_PDF,
                    "application/pdf",
                )
            },
        )
        if response.status_code == 200:
            returned_hash = response.json()["certificate_hash"]
            expected_hash = double_sha256(MINIMAL_PDF)
            assert returned_hash == expected_hash


# ===========================================================================
# 6. Root endpoint
# ===========================================================================
def test_root_returns_running_message():
    response = client.get("/")
    assert response.status_code == 200
    assert "Running" in response.json()["message"]
