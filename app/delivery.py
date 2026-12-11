"""印前交付引擎：把位图做成数码印刷机更容易识别的 PDF。"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import pikepdf
from PIL import Image, ImageOps
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

Image.MAX_IMAGE_PIXELS = 300_000_000

PT_PER_MM = 72.0 / 25.4


def _validate(dpi: float, bleed_mm: float, cmyk: bool) -> None:
    if not 72 <= dpi <= 1200:
        raise ValueError("DPI 必须在 72 到 1200 之间")
    if not 0 <= bleed_mm <= 20:
        raise ValueError("出血必须在 0 到 20 毫米之间")
    if cmyk and not shutil.which("gs"):
        raise ValueError(
            "未安装 Ghostscript，无法转换为 CMYK。请在插件中心复制中文安装命令。"
        )


def _build_base_pdf(
    data: bytes,
    dpi: float,
    bleed_mm: float,
) -> tuple[bytes, dict[str, object]]:
    try:
        with Image.open(io.BytesIO(data)) as opened:
            image = opened.convert("RGBA")
    except Exception as exc:
        raise ValueError(f"无法读取图片：{exc}") from exc

    background = Image.new("RGBA", image.size, (255, 255, 255, 255))
    background.alpha_composite(image)
    image = background.convert("RGB")

    width_pt = image.width / dpi * 72.0
    height_pt = image.height / dpi * 72.0
    bleed_pt = bleed_mm * PT_PER_MM
    page_w = width_pt + 2 * bleed_pt
    page_h = height_pt + 2 * bleed_pt

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(page_w, page_h), pageCompression=1)
    pdf.drawImage(
        ImageReader(image),
        bleed_pt,
        bleed_pt,
        width=width_pt,
        height=height_pt,
    )
    pdf.showPage()
    pdf.save()

    # 裁剪框之外的区域是出血；成品尺寸由 TrimBox 明确声明。
    with pikepdf.open(io.BytesIO(buffer.getvalue())) as document:
        page = document.pages[0]
        page.obj[pikepdf.Name("/MediaBox")] = [0, 0, page_w, page_h]
        page.obj[pikepdf.Name("/CropBox")] = [0, 0, page_w, page_h]
        page.obj[pikepdf.Name("/BleedBox")] = [0, 0, page_w, page_h]
        page.obj[pikepdf.Name("/TrimBox")] = [
            bleed_pt,
            bleed_pt,
            bleed_pt + width_pt,
            bleed_pt + height_pt,
        ]
        output = io.BytesIO()
        document.save(output)

    report = {
        "dpi": dpi,
        "bleed_mm": bleed_mm,
        "page_size_pt": [round(page_w, 2), round(page_h, 2)],
        "trim_size_mm": [
            round(image.width / dpi * 25.4, 2),
            round(image.height / dpi * 25.4, 2),
        ],
        "source_pixels": [image.width, image.height],
    }
    return output.getvalue(), report


def _convert_cmyk(source: bytes) -> bytes:
    with tempfile.TemporaryDirectory(prefix="presscheck-delivery-") as tmp:
        src = Path(tmp) / "input.pdf"
        dst = Path(tmp) / "output.pdf"
        src.write_bytes(source)
        command = [
            "gs",
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-dQUIET",
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.4",
            "-dPDFSETTINGS=/prepress",
            "-dColorConversionStrategy=/CMYK",
            "-sOutputFile=" + str(dst),
            str(src),
        ]
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=180, check=False
        )
        if completed.returncode != 0 or not dst.exists():
            detail = (completed.stderr or completed.stdout or "").strip()[-800:]
            raise ValueError(f"Ghostscript 转换失败：{detail}")
        return dst.read_bytes()


def image_to_print_pdf(
    data: bytes,
    dpi: float = 300,
    bleed_mm: float = 3,
    cmyk: bool = False,
) -> tuple[bytes, dict[str, object]]:
    """生成带出血与 TrimBox 的印刷 PDF。"""
    _validate(dpi, bleed_mm, cmyk)
    pdf, report = _build_base_pdf(data, dpi, bleed_mm)
    notes = [
        f"已按 {dpi:g} DPI 设置成品尺寸，并添加 {bleed_mm:g} 毫米出血。",
        "已写入 MediaBox、CropBox、BleedBox 与 TrimBox。",
    ]
    if cmyk:
        pdf = _convert_cmyk(pdf)
        notes.append("已用 Ghostscript 转换为 CMYK；这不是 PDF/X 认证，请按印厂要求复核输出意图。")
    else:
        notes.append("当前为 RGB 印刷 PDF；如数码机要求 CMYK，请安装 Ghostscript 后启用 CMYK 转换。")
    report["notes"] = notes
    report["cmyk"] = cmyk
    return pdf, report
