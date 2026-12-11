from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_plugin_install_info():
    response = client.get("/api/plugins/install-info?plugin_id=fonttools")
    assert response.status_code == 200
    payload = response.json()
    assert payload["kind"] == "python"
    assert "pypi.tuna.tsinghua.edu.cn" in payload["command"]


def test_upload_limit_is_enforced(monkeypatch, vector_png_bytes):
    import app.main as main_module

    monkeypatch.setattr(main_module, "MAX_UPLOAD_BYTES", 10)
    response = client.post(
        "/api/vectorize",
        files={"file": ("logo.png", vector_png_bytes, "image/png")},
    )
    assert response.status_code == 413
    assert "500MB" in response.json()["detail"]


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_index_page():
    response = client.get("/")
    assert response.status_code == 200
    assert "印前检查台" in response.text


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


def test_rotate_rejects_out_of_range_pages(good_pdf_bytes):
    response = client.post(
        "/api/pdf/rotate",
        files={"file": ("good.pdf", good_pdf_bytes, "application/pdf")},
        data={"angle": "90", "pages": "1,99"},
    )
    assert response.status_code == 422
    assert "超出范围" in response.json()["detail"]


def test_threshold_zero_is_preserved():
    from app.main import _build_vectorize_options

    options = _build_vectorize_options(
        "vtracer", "bw", None, None, None, None, None, None, "2400", "0", "1", "#ffffff"
    )
    assert options.threshold == 0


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
