from __future__ import annotations

from app.config import PreflightProfile
from app.preflight import run_preflight


def _find(checks, check_id):
    return next(check for check in checks if check.id == check_id)


def test_bleed_passes_with_explicit_3mm_boxes(good_pdf_bytes):
    report = run_preflight(
        good_pdf_bytes, "good.pdf", PreflightProfile(bleed_mm=3.0, min_image_dpi=300)
    )
    bleed = _find(report.checks, "bleed")
    assert bleed.status == "pass"
    assert abs(bleed.details["actual_mm"]["left"] - 3.0) < 0.05
    assert report.pages == 1


def test_missing_bleed_and_low_dpi_are_reported(bad_pdf_bytes):
    report = run_preflight(
        bad_pdf_bytes, "bad.pdf", PreflightProfile(bleed_mm=3.0, min_image_dpi=300)
    )
    assert _find(report.checks, "bleed").status == "fail"
    assert _find(report.checks, "image_dpi").status == "fail"
    assert _find(report.checks, "fonts").status == "fail"
    assert _find(report.checks, "output_intent").status == "fail"
    assert report.summary.errors >= 4
    assert report.summary.passed is False
    assert report.summary.score < 100


def test_page_boxes_are_exposed(good_pdf_bytes):
    report = run_preflight(good_pdf_bytes, "good.pdf", PreflightProfile())
    page = report.page_boxes[0]
    assert page.trim is not None
    assert page.bleed is not None
    assert page.size_mm["width"] > 200


def test_rejects_non_pdf():
    try:
        run_preflight(b"not a pdf", "fake.pdf", PreflightProfile())
    except ValueError as exc:
        assert "PDF" in str(exc)
    else:
        raise AssertionError("non-PDF should raise ValueError")


def test_extended_checks_are_present(good_pdf_bytes):
    report = run_preflight(good_pdf_bytes, "good.pdf", PreflightProfile())
    ids = {check.id for check in report.checks}
    assert {
        "safe_margin",
        "font_size",
        "hairline",
        "total_ink",
        "spot_colors",
        "overprint",
    } <= ids


def test_small_text_hairline_and_high_ink_are_reported(ink_pdf_bytes):
    report = run_preflight(ink_pdf_bytes, "ink.pdf", PreflightProfile())
    assert _find(report.checks, "font_size").status == "warn"
    assert _find(report.checks, "hairline").status == "warn"
    assert _find(report.checks, "total_ink").status == "warn"
    assert _find(report.checks, "safe_margin").status == "warn"
    assert report.profile.safe_margin_mm == 3.0
    assert report.profile.max_total_ink == 300.0
