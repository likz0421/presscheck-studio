"""可复现的测试样本：PDF 页面框、低分辨率图片、RGB 位图。"""

from __future__ import annotations

import io

import pikepdf
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.colors import CMYKColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

A4_W, A4_H = A4
PT_3MM = 3.0 * 72.0 / 25.4


def _make_rgb_image(size: int, primary: str, secondary: str) -> ImageReader:
    image = Image.new("RGB", (size, size), primary)
    draw = ImageDraw.Draw(image)
    draw.ellipse((size * 0.15, size * 0.15, size * 0.85, size * 0.85), fill=secondary)
    return ImageReader(image)


@pytest.fixture
def good_pdf_bytes() -> bytes:
    """带 3mm 出血、显式 TrimBox/BleedBox、高分辨率图片。"""
    buffer = io.BytesIO()
    pdf_canvas = canvas.Canvas(buffer, pagesize=A4)
    pdf_canvas.setFont("Helvetica-Bold", 18)
    pdf_canvas.drawString(72, A4_H - 90, "PressCheck Studio / bleed sample")
    pdf_canvas.setFont("Helvetica", 11)
    pdf_canvas.drawString(72, A4_H - 112, "TrimBox inside BleedBox, 3mm bleed on all sides.")

    image_reader = _make_rgb_image(900, "#f4efe5", "#2f5d78")
    pdf_canvas.drawImage(image_reader, 72, 420, width=120, height=120)
    pdf_canvas.showPage()
    pdf_canvas.save()

    data = buffer.getvalue()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        page = pdf.pages[0]
        page.obj[pikepdf.Name("/MediaBox")] = [
            -28.346, -28.346, A4_W + 28.346, A4_H + 28.346,
        ]
        page.obj[pikepdf.Name("/CropBox")] = [0, 0, A4_W, A4_H]
        page.obj[pikepdf.Name("/TrimBox")] = [0, 0, A4_W, A4_H]
        page.obj[pikepdf.Name("/BleedBox")] = [
            -PT_3MM, -PT_3MM, A4_W + PT_3MM, A4_H + PT_3MM,
        ]
        output = io.BytesIO()
        pdf.save(output)
    return output.getvalue()


@pytest.fixture
def bad_pdf_bytes() -> bytes:
    """无出血框、未嵌入系统字体、低分辨率 RGB 图片。"""
    buffer = io.BytesIO()
    pdf_canvas = canvas.Canvas(buffer, pagesize=A4)
    pdf_canvas.setFont("Helvetica", 14)
    pdf_canvas.drawString(72, A4_H - 90, "No bleed, unembedded font, low DPI image")
    image_reader = _make_rgb_image(40, "#f4efe5", "#e04a2f")
    pdf_canvas.drawImage(image_reader, 72, 400, width=240, height=240)
    pdf_canvas.showPage()
    pdf_canvas.save()
    return buffer.getvalue()


@pytest.fixture
def ink_pdf_bytes() -> bytes:
    """包含小字号、细线、高总墨量与黑场的 PDF。"""
    buffer = io.BytesIO()
    pdf_canvas = canvas.Canvas(buffer, pagesize=A4)
    pdf_canvas.setFont("Helvetica", 4)
    pdf_canvas.drawString(4, 4, "tiny text near trim")
    pdf_canvas.setLineWidth(0.1)
    pdf_canvas.line(60, 100, 260, 100)
    pdf_canvas.setFillColor(CMYKColor(0.9, 0.8, 0.7, 0.8))
    pdf_canvas.rect(60, 150, 160, 160, fill=1, stroke=0)
    pdf_canvas.showPage()
    pdf_canvas.save()
    return buffer.getvalue()


@pytest.fixture
def vector_png_bytes() -> bytes:
    image = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 110, 110), fill=(47, 93, 120, 255))
    draw.ellipse((120, 60, 220, 160), fill=(224, 74, 47, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
