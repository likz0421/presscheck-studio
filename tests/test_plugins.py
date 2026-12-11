from __future__ import annotations

from app.config import PreflightProfile
from app.plugins import list_plugins
from app.preflight import run_preflight


def test_plugin_registry_covers_ecosystem():
    plugins = {item["id"]: item for item in list_plugins()}
    assert {
        "fonttools",
        "pypdf",
        "img2pdf",
        "svglib",
        "qpdf",
        "verapdf",
        "pdfcpu",
        "ghostscript",
        "potrace",
        "autotrace",
        "inkscape",
        "poppler",
        "mupdf",
        "tesseract",
        "mangoprint",
        "cyanpdf",
        "rustybara",
        "imprimo",
        "mcp_print",
    } <= set(plugins)
    assert plugins["fonttools"]["available"] is True
    assert plugins["fonttools"]["status"] == "builtin"
    assert plugins["verapdf"]["integration"] == "optional"
    assert plugins["mangoprint"]["integration"] == "reference"


def test_font_detail_check_is_present(good_pdf_bytes):
    report = run_preflight(good_pdf_bytes, "good.pdf", PreflightProfile())
    ids = {check.id for check in report.checks}
    assert "font_details" in ids
    assert "digital_press" in ids
