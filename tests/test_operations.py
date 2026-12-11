from __future__ import annotations

import io
import json
from urllib.parse import unquote

import pikepdf
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.main import app

client = TestClient(app)


def test_plugins_api():
    response = client.get("/api/plugins")
    assert response.status_code == 200
    payload = response.json()
    assert any(item["id"] == "fonttools" and item["available"] for item in payload)


def test_rotate_pdf_api(good_pdf_bytes):
    response = client.post(
        "/api/pdf/rotate",
        files={"file": ("good.pdf", good_pdf_bytes, "application/pdf")},
        data={"angle": "90", "pages": "1"},
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(response.content))
    assert reader.get_page(0).rotation == 90


def test_image_to_pdf_api(vector_png_bytes):
    response = client.post(
        "/api/image/to-pdf",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")


def test_image_to_print_pdf_api(vector_png_bytes):
    response = client.post(
        "/api/delivery/image-to-pdf",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
        data={"dpi": "300", "bleed_mm": "3", "cmyk": "0"},
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    report = json.loads(unquote(response.headers["x-delivery-report"]))
    assert report["dpi"] == 300
    assert report["bleed_mm"] == 3
    with pikepdf.open(io.BytesIO(response.content)) as pdf:
        page = pdf.pages[0]
        assert "/TrimBox" in page.obj
        assert "/BleedBox" in page.obj


def test_svg_to_pdf_api(vector_png_bytes):
    vectorized = client.post(
        "/api/vectorize",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
        data={"preset": "color"},
    )
    assert vectorized.status_code == 200
    svg = vectorized.json()["svg"].encode("utf-8")
    response = client.post(
        "/api/svg/to-pdf",
        files={"file": ("vector.svg", svg, "image/svg+xml")},
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
