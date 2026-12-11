"""生成仓库自带的演示文件：合格出血 PDF、问题 PDF、待矢量化 PNG。"""

from __future__ import annotations

import io
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw
from reportlab.lib.colors import CMYKColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

OUT_DIR = Path(__file__).resolve().parent
A4_W, A4_H = A4
PT_3MM = 3.0 * 72.0 / 25.4


def _image(size: int, bg: str, fg: str) -> ImageReader:
    image = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(image)
    draw.ellipse((size * 0.12, size * 0.12, size * 0.88, size * 0.88), fill=fg)
    return ImageReader(image)


def make_bleed_ok(path: Path) -> None:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, A4_H - 90, "PressCheck Studio / bleed OK")
    c.setFont("Helvetica", 11)
    c.drawString(72, A4_H - 112, "TrimBox inside BleedBox, 3mm on all sides.")
    c.drawImage(_image(900, "#f4efe5", "#2f5d78"), 72, 420, width=120, height=120)
    c.showPage()
    c.save()

    with pikepdf.open(io.BytesIO(buffer.getvalue())) as pdf:
        page = pdf.pages[0]
        page.obj[pikepdf.Name("/MediaBox")] = [
            -28.346, -28.346, A4_W + 28.346, A4_H + 28.346,
        ]
        page.obj[pikepdf.Name("/CropBox")] = [0, 0, A4_W, A4_H]
        page.obj[pikepdf.Name("/TrimBox")] = [0, 0, A4_W, A4_H]
        page.obj[pikepdf.Name("/BleedBox")] = [
            -PT_3MM, -PT_3MM, A4_W + PT_3MM, A4_H + PT_3MM,
        ]
        pdf.save(path)


def make_problem_pdf(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 14)
    c.drawString(72, A4_H - 90, "No bleed / low DPI / unembedded font")
    c.drawImage(_image(40, "#f4efe5", "#e04a2f"), 72, 400, width=240, height=240)
    c.showPage()
    c.save()


def make_ink_warnings(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 4)
    c.drawString(4, 4, "tiny text near trim")
    c.setLineWidth(0.1)
    c.line(60, 100, 260, 100)
    c.setFillColor(CMYKColor(0.9, 0.8, 0.7, 0.8))
    c.rect(60, 150, 160, 160, fill=1, stroke=0)
    c.showPage()
    c.save()


def make_logo(path: Path) -> None:
    image = Image.new("RGBA", (420, 420), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((30, 30, 200, 200), radius=28, fill=(47, 93, 120, 255))
    draw.ellipse((210, 90, 390, 270), fill=(224, 74, 47, 255))
    draw.polygon([(100, 260), (190, 390), (30, 390)], fill=(23, 33, 43, 255))
    image.save(path)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_bleed_ok(OUT_DIR / "bleed_ok.pdf")
    make_problem_pdf(OUT_DIR / "problem.pdf")
    make_ink_warnings(OUT_DIR / "ink_warnings.pdf")
    make_logo(OUT_DIR / "logo_sample.png")
    print("generated:", ", ".join(p.name for p in sorted(OUT_DIR.iterdir())))


if __name__ == "__main__":
    main()
