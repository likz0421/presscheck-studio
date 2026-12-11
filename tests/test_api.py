from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_index_page():
    response = client.get("/")
    assert response.status_code == 200
    assert "PressCheck Studio" in response.text


def test_preflight_api(bad_pdf_bytes):
    response = client.post(
        "/api/preflight",
        files={"file": ("bad.pdf", bad_pdf_bytes, "application/pdf")},
        data={"bleed_mm": "3", "min_dpi": "300"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["pages"] == 1
    assert payload["summary"]["passed"] is False
    assert any(check["id"] == "bleed" for check in payload["checks"])


def test_vectorize_api(vector_png_bytes):
    response = client.post(
        "/api/vectorize",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
        data={"preset": "bw", "max_side": "800"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["svg"].startswith("<svg")
    assert payload["metadata"]["path_count"] > 0


def test_vectorize_api_rejects_bad_options(vector_png_bytes):
    response = client.post(
        "/api/vectorize",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
        data={"preset": "nope"},
    )
    assert response.status_code == 422


def test_preflight_api_accepts_new_thresholds(good_pdf_bytes):
    response = client.post(
        "/api/preflight",
        files={"file": ("good.pdf", good_pdf_bytes, "application/pdf")},
        data={"safe_margin_mm": "5", "min_font_pt": "8", "max_total_ink": "280"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["profile"]["safe_margin_mm"] == 5.0
    assert payload["profile"]["min_font_size_pt"] == 8.0
    assert payload["profile"]["max_total_ink"] == 280.0


def test_vectorize_file_api(vector_png_bytes):
    response = client.post(
        "/api/vectorize/file",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
        data={"preset": "bw"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "attachment" in response.headers["content-disposition"]
    assert response.text.startswith("<svg")
