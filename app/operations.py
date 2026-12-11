"""可选 Python 插件提供的印前文档操作。"""

from __future__ import annotations

import io

from pypdf import PdfReader, PdfWriter

try:
    import img2pdf
except ImportError:
    img2pdf = None

try:
    from reportlab.graphics import renderPDF
    from svglib.svglib import svg2rlg
except ImportError:
    renderPDF = None
    svg2rlg = None

from PIL import Image


def rotate_pdf(data: bytes, pages: set[int] | None, angle: int) -> bytes:
    """使用 pypdf 旋转指定页；pages 为空表示全部页。"""
    if angle not in (90, 180, 270):
        raise ValueError("angle 必须是 90、180 或 270")
    reader = PdfReader(io.BytesIO(data))
    total_pages = len(reader.pages)
    if pages:
        invalid = sorted(page for page in pages if page < 1 or page > total_pages)
        if invalid:
            raise ValueError(
                f"页码超出范围：{invalid[:10]}；文档共 {total_pages} 页"
            )
    writer = PdfWriter()
    for index, page in enumerate(reader.pages, start=1):
        if pages is None or index in pages:
            page.rotate(angle)
        writer.add_page(page)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def image_to_pdf(data: bytes, filename: str) -> bytes:
    """使用 img2pdf 无损封装图片为 PDF；透明图先合成到白底。"""
    if img2pdf is None:
        raise ValueError("img2pdf 插件未安装")
    with Image.open(io.BytesIO(data)) as image:
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            background.alpha_composite(rgba)
            image = background.convert("RGB")
        else:
            image = image.convert("RGB")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
    return img2pdf.convert(buffer.getvalue())


def svg_to_pdf(svg: str) -> bytes:
    """使用 svglib + ReportLab 把 SVG 转为 PDF。"""
    if svg2rlg is None or renderPDF is None:
        raise ValueError("svglib 插件未安装")
    temp_svg = io.BytesIO(svg.encode("utf-8"))
    temp_svg.name = "vector.svg"
    drawing = svg2rlg(temp_svg)
    if drawing is None:
        raise ValueError("无法解析 SVG")
    output = io.BytesIO()
    renderPDF.drawToFile(drawing, output, "vector.pdf")
    return output.getvalue()
