"""PDF 印前检查引擎。

设计原则：
- pikepdf 负责读取页面框与 PDF 结构（低层、准确）。
- PyMuPDF 负责读取字体、图片、注释与内容流（高层、信息丰富）。
- 所有检查输出统一的 CheckResult，便于 API、报告与前端共用。

本模块提供的是工程化启发式检查，不能替代印刷厂的最终 RIP 预检或 PDF/X 认证。
"""

from __future__ import annotations

import io
import re
from typing import Any, Iterable

import pikepdf

try:
    import pymupdf as fitz
except ImportError:  # PyMuPDF 1.24 及更早版本只提供 fitz 模块名
    import fitz

try:
    from fontTools.ttLib import TTFont
except ImportError:  # fontTools 是可选增强插件
    TTFont = None

from .config import MM_PER_PT, PreflightProfile, pt_to_mm
from .plugins.validators import run_available_validators
from .schemas import (
    CheckResult,
    PageBoxes,
    PreflightProfileOut,
    PreflightReport,
    PreflightSummary,
)

_RGB_OP_RE = re.compile(rb"(?:[+-]?[\d.]+\s+){3}(?:rg|RG)\b")
_CMYK_OP_RE = re.compile(
    rb"([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+k\b"
)
_OVERPRINT_OP_RE = re.compile(rb"(?<![/\w])[Oo](?=\s|$)")


def _strip_pdf_strings(stream: bytes) -> bytes:
    """移除 PDF 内容流里的字面字符串，避免把文本当成绘图运算符。"""
    output = bytearray()
    depth = 0
    escaped = False
    for byte in stream:
        if depth == 0:
            if byte == 0x28:  # '('
                depth = 1
                escaped = False
                continue
            output.append(byte)
            continue
        if escaped:
            escaped = False
            continue
        if byte == 0x5C:  # backslash
            escaped = True
        elif byte == 0x28:
            depth += 1
        elif byte == 0x29:  # ')'
            depth -= 1
    return bytes(output)


def _check(
    id: str,
    title: str,
    status: str,
    severity: str,
    message: str,
    *,
    page: int | None = None,
    details: dict[str, Any] | None = None,
    fix: str | None = None,
) -> CheckResult:
    return CheckResult(
        id=id,
        title=title,
        status=status,
        severity=severity,
        page=page,
        message=message,
        details=details or {},
        fix=fix,
    )


def _box(page: pikepdf.Page, name: str) -> list[float] | None:
    """读取页面框。MediaBox/CropBox 支持继承，其余为页面级属性。"""
    raw = None
    try:
        raw = page.obj.get(pikepdf.Name("/" + name))
    except Exception:
        raw = None
    if raw is None and name in ("MediaBox", "CropBox"):
        try:
            raw = getattr(page, name.lower())
        except Exception:
            raw = None
    if raw is None:
        return None
    try:
        values = [float(v) for v in raw]
    except Exception:
        return None
    if len(values) != 4:
        return None
    x0, y0, x1, y1 = values
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


def _contains(outer: list[float], inner: list[float], tol: float) -> bool:
    return (
        outer[0] <= inner[0] + tol
        and outer[1] <= inner[1] + tol
        and outer[2] >= inner[2] - tol
        and outer[3] >= inner[3] - tol
    )


def _bleed_amounts(trim: list[float], bleed: list[float]) -> dict[str, float]:
    """返回四边实际出血量，单位 pt。"""
    return {
        "left": trim[0] - bleed[0],
        "bottom": trim[1] - bleed[1],
        "right": bleed[2] - trim[2],
        "top": bleed[3] - trim[3],
    }


def _page_boxes(page: pikepdf.Page, page_no: int) -> PageBoxes:
    media = _box(page, "MediaBox") or [0.0, 0.0, 595.276, 841.89]
    crop = _box(page, "CropBox") or media
    trim = _box(page, "TrimBox")
    bleed = _box(page, "BleedBox")
    art = _box(page, "ArtBox")
    size_ref = trim or crop
    try:
        rotation = int(page.obj.get(pikepdf.Name("/Rotate"), 0)) % 360
    except Exception:
        rotation = 0
    return PageBoxes(
        page=page_no,
        media=[round(v, 3) for v in media],
        crop=[round(v, 3) for v in crop],
        trim=[round(v, 3) for v in trim] if trim else None,
        bleed=[round(v, 3) for v in bleed] if bleed else None,
        art=[round(v, 3) for v in art] if art else None,
        rotation=rotation,
        size_mm={
            "width": round((size_ref[2] - size_ref[0]) * MM_PER_PT, 2),
            "height": round((size_ref[3] - size_ref[1]) * MM_PER_PT, 2),
        },
    )


def _check_geometry(
    boxes: PageBoxes,
    profile: PreflightProfile,
) -> list[CheckResult]:
    page = boxes.page
    trim = boxes.trim
    bleed = boxes.bleed
    crop = boxes.crop
    media = boxes.media
    tol = profile.box_tolerance_pt
    results: list[CheckResult] = []

    trim_missing = trim is None
    if trim_missing:
        trim = crop

    if bleed is None:
        results.append(
            _check(
                "bleed",
                "出血线",
                "fail" if profile.require_bleedbox else "warn",
                "error" if profile.require_bleedbox else "warning",
                "未声明 BleedBox，无法确认出血范围。",
                page=page,
                details={"required_mm": profile.bleed_mm, "trim_missing": trim_missing},
                fix="在排版软件导出 PDF 时勾选出血（通常 3mm），或直接用 pikepdf 写入 /BleedBox。",
            )
        )
    else:
        amounts = _bleed_amounts(trim, bleed)
        actual_mm = {k: pt_to_mm(v) for k, v in amounts.items()}
        min_side = min(amounts.values())
        if min_side < profile.bleed_pt - tol:
            insufficient = [k for k, v in amounts.items() if v < profile.bleed_pt - tol]
            results.append(
                _check(
                    "bleed",
                    "出血线",
                    "fail",
                    "error",
                    f"出血不足：{', '.join(insufficient)} 边小于 {profile.bleed_mm:g}mm。",
                    page=page,
                    details={
                        "required_mm": profile.bleed_mm,
                        "actual_mm": actual_mm,
                        "insufficient_sides": insufficient,
                        "trim_missing": trim_missing,
                    },
                    fix="将背景/色块延伸到裁切线外至少 3mm，并重新导出带 BleedBox 的 PDF。",
                )
            )
        else:
            results.append(
                _check(
                    "bleed",
                    "出血线",
                    "pass",
                    "info",
                    f"四边出血均不小于 {profile.bleed_mm:g}mm。",
                    page=page,
                    details={
                        "required_mm": profile.bleed_mm,
                        "actual_mm": actual_mm,
                        "trim_missing": trim_missing,
                    },
                )
            )

    issues: list[str] = []
    if trim_missing:
        issues.append("未声明 TrimBox，已用 CropBox 作为成品尺寸参考")
    if bleed is not None and not _contains(bleed, trim, tol):
        issues.append("TrimBox 未被 BleedBox 完全包含")
    if bleed and not _contains(media, bleed, tol):
        issues.append("BleedBox 超出 MediaBox")
    if not _contains(media, crop, tol):
        issues.append("CropBox 超出 MediaBox")

    if issues:
        has_error = trim_missing and profile.require_trimbox
        results.append(
            _check(
                "page_boxes",
                "页面框层级",
                "fail" if has_error else "warn",
                "error" if has_error else "warning",
                "；".join(issues) + "。",
                page=page,
                details={
                    "media": media,
                    "crop": crop,
                    "trim": trim,
                    "bleed": bleed,
                    "trim_missing": trim_missing,
                },
                fix="建议页面框满足 TrimBox ⊂ BleedBox ⊂ MediaBox，并显式写入 TrimBox。",
            )
        )
    else:
        results.append(
            _check(
                "page_boxes",
                "页面框层级",
                "pass",
                "info",
                "MediaBox / CropBox / TrimBox / BleedBox 关系正常。",
                page=page,
                details={"media": media, "crop": crop, "trim": trim, "bleed": bleed},
            )
        )

    return results


def _check_output_intent(pdf: pikepdf.Pdf, profile: PreflightProfile) -> CheckResult:
    try:
        intents = pdf.Root.get(pikepdf.Name("/OutputIntents"))
    except Exception:
        intents = None
    has_pdfx = False
    subtypes: list[str] = []
    if intents is not None:
        try:
            for item in intents:
                for key in ("/OutputIntentSubtype", "/S"):
                    try:
                        value = str(item.get(pikepdf.Name(key), ""))
                    except Exception:
                        value = ""
                    if value and value not in subtypes:
                        subtypes.append(value)
                    if "GTS_PDFX" in value or "PDFX" in value.upper():
                        has_pdfx = True
        except TypeError:
            pass
    if has_pdfx:
        return _check(
            "output_intent",
            "PDF/X 输出意图",
            "pass",
            "info",
            "检测到 PDF/X 输出意图声明。",
            details={"subtypes": subtypes},
        )
    status = "fail" if profile.require_output_intent else "warn"
    severity = "error" if profile.require_output_intent else "warning"
    return _check(
        "output_intent",
        "PDF/X 输出意图",
        status,
        severity,
        "未检测到 PDF/X 输出意图（GTS_PDFX），交付印厂前建议补齐。",
        details={"subtypes": subtypes},
        fix="在导出设置中选择 PDF/X-1a、PDF/X-3 或 PDF/X-4，或使用 Ghostscript/pikepdf 写入 OutputIntent。",
    )


def _font_is_embedded(doc: fitz.Document, xref: int, font_type: str) -> tuple[bool, str]:
    if font_type == "Type3":
        return False, "Type3 位图/轮廓字体需人工确认"
    try:
        descriptor = doc.xref_get_key(xref, "FontDescriptor")
        if descriptor and descriptor[0] == "xref":
            doxref = int(descriptor[1].split()[0])
            for key in ("FontFile", "FontFile2", "FontFile3"):
                if doc.xref_get_key(doxref, key)[0] != "null":
                    return True, ""
    except Exception:
        pass
    try:
        descendants = doc.xref_get_key(xref, "DescendantFonts")
        if descendants and descendants[0] == "array":
            match = re.search(rb"(\d+)\s+0\s+R", descendants[1].encode("latin-1"))
            if match:
                return _font_is_embedded(doc, int(match.group(1)), font_type)
    except Exception:
        pass
    return False, "未找到 FontFile/FontFile2/FontFile3"


def _check_fonts(doc: fitz.Document) -> list[CheckResult]:
    unembedded: list[dict[str, Any]] = []
    type3: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for page_no, page in enumerate(doc, start=1):
        for item in page.get_fonts(full=True):
            xref, ext, font_type, basefont = item[0], item[1], item[2], item[3]
            key = (xref, basefont)
            if key in seen:
                continue
            seen.add(key)
            embedded, reason = _font_is_embedded(doc, xref, font_type)
            record = {
                "page": page_no,
                "name": basefont,
                "type": font_type,
                "xref": xref,
                "reason": reason,
            }
            if not embedded:
                if font_type == "Type3":
                    type3.append(record)
                else:
                    unembedded.append(record)
    results: list[CheckResult] = []
    if unembedded:
        results.append(
            _check(
                "fonts",
                "字体嵌入",
                "fail",
                "error",
                f"发现 {len(unembedded)} 个未嵌入字体。",
                details={"fonts": unembedded[:20], "more": max(0, len(unembedded) - 20)},
                fix="导出 PDF 时勾选“嵌入所有字体”，或将文字转为轮廓后再交付。",
            )
        )
    else:
        results.append(
            _check("fonts", "字体嵌入", "pass", "info", "所有可检测字体均已嵌入。")
        )
    if type3:
        results.append(
            _check(
                "type3_fonts",
                "Type3 字体",
                "warn",
                "warning",
                f"发现 {len(type3)} 个 Type3 字体，建议人工确认输出效果。",
                details={"fonts": type3[:20]},
                fix="优先使用 OpenType/TrueType 字体并嵌入，避免 Type3 在 RIP 上解释不一致。",
            )
        )
    return results


def _image_colorspace(doc: fitz.Document, xref: int, fallback: Any) -> str:
    # get_images(full=True) 给出的是可读名称，优先使用；extract_image 的数字编码按 PyMuPDF 约定解析。
    if fallback and not isinstance(fallback, int):
        name = str(fallback)
        if name and name != "Unknown":
            return name
    try:
        extracted = doc.extract_image(xref)
        cs = extracted.get("colorspace")
        if cs:
            return {1: "DeviceGray", 2: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK"}.get(
                int(cs), f"Colorspace({cs})"
            )
    except Exception:
        pass
    return "Unknown"


def _check_images(doc: fitz.Document, profile: PreflightProfile) -> CheckResult:
    low: list[dict[str, Any]] = []
    inspected = 0
    for page_no, page in enumerate(doc, start=1):
        images = page.get_images(full=True)
        soft_masks = {int(img[1]) for img in images if img[1]}
        for img in images:
            xref = int(img[0])
            if xref in soft_masks:
                continue
            width, height = int(img[2]), int(img[3])
            try:
                rects = page.get_image_rects(xref)
            except Exception:
                rects = []
            if not rects:
                continue
            colorspace = _image_colorspace(doc, xref, img[5])
            for rect in rects:
                if rect.width <= 0 or rect.height <= 0:
                    continue
                dpi_w = width / (rect.width / 72.0)
                dpi_h = height / (rect.height / 72.0)
                dpi = min(dpi_w, dpi_h)
                inspected += 1
                if dpi < profile.min_image_dpi:
                    low.append(
                        {
                            "page": page_no,
                            "xref": xref,
                            "pixel_size": [width, height],
                            "placed_pt": [round(rect.width, 2), round(rect.height, 2)],
                            "effective_dpi": round(dpi, 1),
                            "colorspace": colorspace,
                        }
                    )
    if low:
        low.sort(key=lambda item: item["effective_dpi"])
        return _check(
            "image_dpi",
            "图片有效分辨率",
            "fail",
            "error",
            f"{len(low)} 处图片有效分辨率低于 {profile.min_image_dpi:g} DPI。",
            details={"checked_placements": inspected, "low": low[:20], "more": max(0, len(low) - 20)},
            fix="提高源图分辨率，或缩小图片在版面中的放置尺寸；印刷常用 300 DPI。",
        )
    return _check(
        "image_dpi",
        "图片有效分辨率",
        "pass",
        "info",
        f"已检查 {inspected} 处图片放置，均不低于 {profile.min_image_dpi:g} DPI。",
        details={"checked_placements": inspected},
    )


def _check_rgb(doc: fitz.Document) -> CheckResult:
    rgb_images: list[dict[str, Any]] = []
    rgb_ops: list[dict[str, Any]] = []
    seen_images: set[int] = set()
    for page_no, page in enumerate(doc, start=1):
        images = page.get_images(full=True)
        soft_masks = {int(img[1]) for img in images if img[1]}
        for img in images:
            xref = int(img[0])
            if xref in soft_masks:
                continue
            if xref in seen_images:
                continue
            seen_images.add(xref)
            cs = _image_colorspace(doc, xref, img[5]).upper()
            if "RGB" in cs:
                rgb_images.append({"page": page_no, "xref": xref, "colorspace": cs})
        try:
            contents = page.get_contents()
        except Exception:
            contents = []
        count = 0
        for xref in contents or []:
            try:
                stream = _strip_pdf_strings(doc.xref_stream(xref) or b"")
                count += len(_RGB_OP_RE.findall(stream))
            except Exception:
                continue
        if count:
            rgb_ops.append({"page": page_no, "operator_count": count})

    if rgb_images or rgb_ops:
        return _check(
            "color_mode",
            "色彩模式",
            "warn",
            "warning",
            "检测到 RGB 图像或 RGB 绘制指令；如印厂要求 CMYK，请先转换。",
            details={"rgb_images": rgb_images[:20], "rgb_operators": rgb_ops},
            fix="按印厂 ICC 配置转换为 CMYK，或确认其接受 RGB 输出（PDF/X-4 场景常见）。",
        )
    return _check(
        "color_mode", "色彩模式", "pass", "info", "未检测到 RGB 图像或 RGB 绘制指令。"
    )


def _check_annotations(doc: fitz.Document) -> CheckResult:
    total = 0
    by_page: list[dict[str, int]] = []
    for page_no, page in enumerate(doc, start=1):
        try:
            count = sum(1 for _ in page.annots() or [])
        except Exception:
            count = 0
        if count:
            by_page.append({"page": page_no, "count": count})
            total += count
    if total:
        return _check(
            "annotations",
            "交互与注释",
            "warn",
            "warning",
            f"发现 {total} 个注释/链接/表单元素，可能不适合最终印刷。",
            details={"total": total, "pages": by_page[:20]},
            fix="导出前删除链接、批注、书签与表单域，仅保留印刷内容。",
        )
    return _check("annotations", "交互与注释", "pass", "info", "未发现注释或交互元素。")


def _check_page_size(doc: fitz.Document) -> CheckResult:
    sizes: dict[str, list[int]] = {}
    for page_no, page in enumerate(doc, start=1):
        rect = page.mediabox
        key = f"{round(rect.width, 1)}x{round(rect.height, 1)}"
        sizes.setdefault(key, []).append(page_no)
    if len(sizes) > 1:
        return _check(
            "page_size",
            "页面尺寸一致性",
            "warn",
            "warning",
            f"检测到 {len(sizes)} 种 MediaBox 尺寸。",
            details={
                "sizes_pt": {
                    key: {"pages": pages[:20], "count": len(pages)}
                    for key, pages in sizes.items()
                }
            },
            fix="确认封面、内页尺寸是否按设计允许不同；否则统一页面尺寸。",
        )
    return _check(
        "page_size",
        "页面尺寸一致性",
        "pass",
        "info",
        f"所有页面 MediaBox 尺寸一致：{next(iter(sizes))} pt。",
        details={"sizes_pt": list(sizes)},
    )


def _near_edge(bbox: list[float], trim: list[float], inner: list[float]) -> bool:
    """判断对象是否落在裁切区内但侵入安全边距。"""
    intersects_trim = (
        bbox[2] > trim[0] and bbox[0] < trim[2]
        and bbox[3] > trim[1] and bbox[1] < trim[3]
    )
    if not intersects_trim:
        return False
    return (
        bbox[0] < inner[0]
        or bbox[1] < inner[1]
        or bbox[2] > inner[2]
        or bbox[3] > inner[3]
    )


def _check_safe_margin(
    doc: fitz.Document,
    profile: PreflightProfile,
    page_boxes: list[PageBoxes],
) -> CheckResult:
    safe_pt = profile.safe_margin_pt
    violations: list[dict[str, Any]] = []
    box_map = {box.page: box for box in page_boxes}

    for page_no, page in enumerate(doc, start=1):
        box = box_map.get(page_no)
        if box is None:
            continue
        trim = box.trim or box.crop
        inner = [
            trim[0] + safe_pt,
            trim[1] + safe_pt,
            trim[2] - safe_pt,
            trim[3] - safe_pt,
        ]
        if inner[0] >= inner[2] or inner[1] >= inner[3]:
            continue
        trim_area = max(1.0, (trim[2] - trim[0]) * (trim[3] - trim[1]))

        try:
            text_data = page.get_text("dict")
        except Exception:
            text_data = {"blocks": []}
        for block in text_data.get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    bbox = span.get("bbox")
                    if bbox and _near_edge(list(bbox), trim, inner):
                        violations.append(
                            {
                                "page": page_no,
                                "type": "text",
                                "text": span.get("text", "")[:60],
                                "bbox": [round(v, 1) for v in bbox],
                            }
                        )

        for img in page.get_images(full=True):
            try:
                rects = page.get_image_rects(img[0])
            except Exception:
                rects = []
            for rect in rects:
                if rect.width * rect.height / trim_area >= 0.6:
                    continue
                bbox = [rect.x0, rect.y0, rect.x1, rect.y1]
                if _near_edge(bbox, trim, inner):
                    violations.append(
                        {
                            "page": page_no,
                            "type": "image",
                            "bbox": [round(v, 1) for v in bbox],
                        }
                    )

        try:
            drawings = page.get_drawings()
        except Exception:
            drawings = []
        for drawing in drawings:
            rect = drawing.get("rect")
            if rect is None:
                continue
            bbox = [rect.x0, rect.y0, rect.x1, rect.y1]
            if (rect.width * rect.height) / trim_area >= 0.6:
                continue
            if _near_edge(bbox, trim, inner):
                violations.append(
                    {
                        "page": page_no,
                        "type": "vector",
                        "bbox": [round(v, 1) for v in bbox],
                    }
                )

    if violations:
        return _check(
            "safe_margin",
            "安全边距",
            "warn",
            "warning",
            f"{len(violations)} 处文字/对象进入裁切线内 {profile.safe_margin_mm:g}mm 安全区。",
            details={
                "safe_margin_mm": profile.safe_margin_mm,
                "violations": violations[:20],
                "more": max(0, len(violations) - 20),
            },
            fix="把正文、页码和关键图形移出安全区；满版背景与出血图形可忽略此项。",
        )
    return _check(
        "safe_margin",
        "安全边距",
        "pass",
        "info",
        f"未发现内容侵入 {profile.safe_margin_mm:g}mm 安全边距。",
        details={"safe_margin_mm": profile.safe_margin_mm},
    )


def _check_font_sizes(doc: fitz.Document, profile: PreflightProfile) -> CheckResult:
    small: list[dict[str, Any]] = []
    for page_no, page in enumerate(doc, start=1):
        try:
            text_data = page.get_text("dict")
        except Exception:
            continue
        for block in text_data.get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    size = float(span.get("size", 0) or 0)
                    if 0 < size < profile.min_font_size_pt:
                        small.append(
                            {
                                "page": page_no,
                                "size_pt": round(size, 2),
                                "text": span.get("text", "")[:40],
                            }
                        )
    if small:
        return _check(
            "font_size",
            "小字号",
            "warn",
            "warning",
            f"发现 {len(small)} 处字号小于 {profile.min_font_size_pt:g}pt。",
            details={"min_pt": profile.min_font_size_pt, "spans": small[:20]},
            fix="正文建议不小于 6pt；小字号需确认印刷机与纸张条件下可清晰辨认。",
        )
    return _check(
        "font_size",
        "小字号",
        "pass",
        "info",
        f"未发现小于 {profile.min_font_size_pt:g}pt 的文字。",
        details={"min_pt": profile.min_font_size_pt},
    )


def _check_hairlines(doc: fitz.Document, profile: PreflightProfile) -> CheckResult:
    thin: list[dict[str, Any]] = []
    for page_no, page in enumerate(doc, start=1):
        try:
            drawings = page.get_drawings()
        except Exception:
            continue
        for drawing in drawings:
            width = drawing.get("width")
            if width is None:
                continue
            try:
                width = float(width)
            except Exception:
                continue
            if 0 < width < profile.min_stroke_pt:
                rect = drawing.get("rect")
                thin.append(
                    {
                        "page": page_no,
                        "width_pt": round(width, 3),
                        "bbox": (
                            [round(v, 1) for v in (rect.x0, rect.y0, rect.x1, rect.y1)]
                            if rect is not None
                            else None
                        ),
                    }
                )
    if thin:
        return _check(
            "hairline",
            "细线宽",
            "warn",
            "warning",
            f"发现 {len(thin)} 条细于 {profile.min_stroke_pt:g}pt 的线。",
            details={"min_pt": profile.min_stroke_pt, "lines": thin[:20]},
            fix="印刷细线建议不小于 0.25pt；反白细线应适当加粗。",
        )
    return _check(
        "hairline",
        "细线宽",
        "pass",
        "info",
        f"未发现细于 {profile.min_stroke_pt:g}pt 的线。",
        details={"min_pt": profile.min_stroke_pt},
    )


def _is_spot_color_space(value: Any) -> bool:
    try:
        if isinstance(value, pikepdf.Array) and len(value) > 0:
            return str(value[0]) in ("/Separation", "/DeviceN")
    except Exception:
        pass
    return False


def _scan_spot_resources(
    resources: Any,
    page_no: int,
    found: list[dict[str, Any]],
    depth: int = 0,
) -> None:
    if resources is None or depth > 5:
        return
    try:
        color_spaces = resources.get("/ColorSpace")
        if color_spaces is not None:
            if _is_spot_color_space(color_spaces):
                found.append({"page": page_no, "space": "Separation/DeviceN"})
            elif isinstance(color_spaces, pikepdf.Dictionary):
                for _name, value in color_spaces.items():
                    if _is_spot_color_space(value):
                        found.append(
                            {"page": page_no, "space": str(value[0])}
                        )
        xobjects = resources.get("/XObject")
        if xobjects is not None:
            for _name, xobject in xobjects.items():
                if hasattr(xobject, "get"):
                    _scan_spot_resources(
                        xobject.get("/Resources"), page_no, found, depth + 1
                    )
    except Exception:
        pass


def _check_spot_colors(pdf: pikepdf.Pdf) -> CheckResult:
    found: list[dict[str, Any]] = []
    for page_no, page in enumerate(pdf.pages, start=1):
        resources = None
        try:
            resources = page.obj.get(pikepdf.Name("/Resources"))
        except Exception:
            resources = None
        if resources is None:
            try:
                resources = page.resources
            except Exception:
                resources = None
        _scan_spot_resources(resources, page_no, found)
    if found:
        return _check(
            "spot_colors",
            "专色",
            "warn",
            "warning",
            f"发现 {len(found)} 处 Separation/DeviceN 专色定义，请确认印版与分色设置。",
            details={"spaces": found[:20]},
            fix="核对印厂是否支持该专色，并确认是否需要转换为 CMYK 或保留专色版。",
        )
    return _check(
        "spot_colors", "专色", "pass", "info", "未发现 Separation/DeviceN 专色定义。"
    )


def _check_overprint(pdf: pikepdf.Pdf, doc: fitz.Document) -> CheckResult:
    gs_hits: list[dict[str, Any]] = []
    for page_no, page in enumerate(pdf.pages, start=1):
        try:
            resources = page.obj.get(pikepdf.Name("/Resources")) or page.resources
        except Exception:
            resources = None
        if resources is None:
            continue
        try:
            ext = resources.get(pikepdf.Name("/ExtGState"))
        except Exception:
            ext = None
        if ext is None:
            continue
        for name, state in ext.items():
            try:
                if bool(state.get(pikepdf.Name("/Overprint"), False)):
                    gs_hits.append({"page": page_no, "extgstate": str(name)})
            except Exception:
                continue
    op_hits: list[dict[str, Any]] = []
    for page_no, page in enumerate(doc, start=1):
        try:
            contents = page.get_contents() or []
        except Exception:
            contents = []
        for xref in contents:
            try:
                stream = _strip_pdf_strings(doc.xref_stream(xref) or b"")
            except Exception:
                continue
            if _OVERPRINT_OP_RE.search(stream):
                op_hits.append({"page": page_no, "xref": xref})
                break
    hits = gs_hits + op_hits
    if hits:
        return _check(
            "overprint",
            "叠印",
            "warn",
            "warning",
            "检测到叠印设置或叠印指令，需人工确认分色与套印效果。",
            details={"extgstate": gs_hits[:20], "content_operators": op_hits[:20]},
            fix="检查文字/线条是否故意叠印；非预期叠印应在排版软件中关闭。",
        )
    return _check("overprint", "叠印", "pass", "info", "未检测到叠印设置。")


def _check_total_ink(doc: fitz.Document, profile: PreflightProfile) -> CheckResult:
    high: list[dict[str, Any]] = []
    rich_black: list[dict[str, Any]] = []
    for page_no, page in enumerate(doc, start=1):
        try:
            contents = page.get_contents() or []
        except Exception:
            contents = []
        for xref in contents:
            try:
                stream = _strip_pdf_strings(doc.xref_stream(xref) or b"")
            except Exception:
                continue
            for match in _CMYK_OP_RE.finditer(stream):
                values = [float(match.group(i)) for i in range(1, 5)]
                total = sum(values)
                record = {
                    "page": page_no,
                    "cmyk": [round(v, 3) for v in values],
                    "total_percent": round(total * 100, 1),
                }
                if total * 100 > profile.max_total_ink:
                    high.append(record)
                if all(v > 0.5 for v in values):
                    rich_black.append(record)
    if high or rich_black:
        return _check(
            "total_ink",
            "总墨量与黑场",
            "warn",
            "warning",
            f"检测到 {len(high)} 处总墨量超过 {profile.max_total_ink:g}% 或 "
            f"{len(rich_black)} 处高黑场，需结合纸张与油墨确认。",
            details={
                "max_total_ink_percent": profile.max_total_ink,
                "high_ink": high[:20],
                "rich_black": rich_black[:20],
                "heuristic": "仅解析内容流中的显式 CMYK 绘制指令，不含图像像素统计。",
            },
            fix="按印厂总墨量上限调整深色区域；大面积黑底建议使用合适黑场配方而非四色满版。",
        )
    return _check(
        "total_ink",
        "总墨量与黑场",
        "pass",
        "info",
        f"未发现超过 {profile.max_total_ink:g}% 的显式 CMYK 填色。",
        details={
            "max_total_ink_percent": profile.max_total_ink,
            "heuristic": "仅解析内容流中的显式 CMYK 绘制指令，不含图像像素统计。",
        },
    )


def _check_font_details(doc: fitz.Document) -> CheckResult:
    """用 fontTools 深度解析已嵌入字体（插件能力）。"""
    if TTFont is None:
        return _check(
            "font_details",
            "字体深度解析",
            "info",
            "info",
            "fontTools 未安装，跳过字体表深度解析。",
            details={"plugin": "fontTools"},
        )

    fonts: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    seen: set[int] = set()
    for page_no, page in enumerate(doc, start=1):
        for item in page.get_fonts(full=True):
            xref = int(item[0])
            if xref in seen:
                continue
            seen.add(xref)
            try:
                name, ext, font_type, content = doc.extract_font(xref)
            except Exception:
                continue
            if not content or ext.lower() not in {"ttf", "otf", "cff", "pfb"}:
                continue
            record: dict[str, Any] = {
                "page": page_no,
                "name": name,
                "type": font_type,
                "format": ext,
                "bytes": len(content),
            }
            try:
                font = TTFont(io.BytesIO(content), lazy=True)
                glyph_order = font.getGlyphOrder()
                record["glyph_count"] = len(glyph_order)
                record["has_notdef"] = ".notdef" in glyph_order
                record["units_per_em"] = (
                    font["head"].unitsPerEm if "head" in font else None
                )
                try:
                    names = font["name"].names
                    family = next(
                        (n.toUnicode() for n in names if n.nameID == 1),
                        name,
                    )
                    record["family"] = family
                except Exception:
                    record["family"] = name
                font.close()
                if not record["has_notdef"]:
                    issues.append(
                        {
                            "page": page_no,
                            "font": name,
                            "reason": "缺少 .notdef 字形",
                        }
                    )
            except Exception as exc:
                issues.append(
                    {
                        "page": page_no,
                        "font": name,
                        "reason": f"字体表解析失败：{type(exc).__name__}",
                    }
                )
            fonts.append(record)

    if issues:
        return _check(
            "font_details",
            "字体深度解析",
            "warn",
            "warning",
            f"fontTools 发现 {len(issues)} 个嵌入字体细节问题。",
            details={"plugin": "fontTools", "fonts": fonts[:20], "issues": issues[:20]},
            fix="重新嵌入完整字体子集，或改用正规 OpenType/TrueType 字体导出。",
        )
    return _check(
        "font_details",
        "字体深度解析",
        "pass",
        "info",
        f"fontTools 解析了 {len(fonts)} 个嵌入字体，未发现结构性问题。",
        details={"plugin": "fontTools", "fonts": fonts[:20]},
    )


def _digital_press_summary(checks: Iterable[CheckResult]) -> CheckResult:
    """把技术检查翻译成数码印刷交付结论。"""
    all_checks = list(checks)

    def failed(check_id: str) -> bool:
        return any(c.id == check_id and c.status == "fail" for c in all_checks)

    def warned(check_id: str) -> bool:
        return any(c.id == check_id and c.status == "warn" for c in all_checks)

    blockers: list[str] = []
    cautions: list[str] = []
    if failed("bleed"):
        blockers.append("出血不足")
    if failed("page_boxes"):
        blockers.append("页面框缺失或层级错误")
    if failed("fonts") or failed("font_details"):
        blockers.append("字体未嵌入或字体表异常")
    if failed("image_dpi"):
        blockers.append("图片精度低于 300 DPI")
    if warned("color_mode"):
        cautions.append("存在 RGB 内容，需确认数码机是否接受")
    if failed("output_intent"):
        cautions.append("缺少 PDF/X 输出意图，部分数码机要求补齐")
    if warned("overprint") or warned("spot_colors") or warned("total_ink"):
        cautions.append("专色、叠印或总墨量需与印厂确认")

    if blockers:
        return _check(
            "digital_press",
            "数码机交付结论",
            "fail",
            "error",
            "暂不建议直接上机：" + "、".join(blockers) + "。",
            details={
                "blockers": blockers,
                "cautions": cautions,
                "meaning": "这些项目可能导致裁切露白、字体替换、图片发虚或页面被拒收。",
            },
            fix="先按上方错误项修复，再重新导出 PDF 检查。",
        )
    if cautions:
        return _check(
            "digital_press",
            "数码机交付结论",
            "warn",
            "warning",
            "基本可交付，但需确认：" + "、".join(cautions) + "。",
            details={
                "blockers": blockers,
                "cautions": cautions,
                "meaning": "不同数码机对 RGB、PDF/X、专色与叠印的接受程度不同。",
            },
            fix="交付前向印厂确认色彩与输出意图要求。",
        )
    return _check(
        "digital_press",
        "数码机交付结论",
        "pass",
        "info",
        "关键项目均已通过，可按本文件内容交付数码机。",
        details={
            "blockers": blockers,
            "cautions": cautions,
            "meaning": "仍建议以印厂实际色彩配置与打样为最终依据。",
        },
    )


def _summary(checks: Iterable[CheckResult]) -> PreflightSummary:
    errors = sum(1 for c in checks if c.severity == "error")
    warnings = sum(1 for c in checks if c.severity == "warning")
    infos = sum(1 for c in checks if c.status == "pass")
    score = max(0, 100 - errors * 15 - warnings * 4)
    return PreflightSummary(
        passed=errors == 0,
        score=score,
        errors=errors,
        warnings=warnings,
        infos=infos,
    )


def run_preflight(data: bytes, filename: str, profile: PreflightProfile) -> PreflightReport:
    """对 PDF 字节流执行检查，返回结构化报告。"""
    if not data:
        raise ValueError("文件为空")
    if not data.startswith(b"%PDF"):
        raise ValueError("文件不是 PDF（缺少 %PDF 头）")

    checks: list[CheckResult] = []
    page_boxes: list[PageBoxes] = []

    try:
        doc_context = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"无法解析 PDF：{exc}") from exc

    with doc_context as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，请先解除密码保护")
        try:
            with pikepdf.open(io.BytesIO(data)) as pdf:
                if pdf.is_encrypted:
                    raise ValueError("PDF 已加密，请先解除密码保护")
                for page_no, page in enumerate(pdf.pages, start=1):
                    boxes = _page_boxes(page, page_no)
                    page_boxes.append(boxes)
                    checks.extend(_check_geometry(boxes, profile))
                checks.append(_check_output_intent(pdf, profile))
                checks.append(_check_spot_colors(pdf))
                checks.append(_check_overprint(pdf, doc))
                page_count = len(pdf.pages)
        except pikepdf.PdfError as exc:
            raise ValueError(f"无法解析 PDF：{exc}") from exc

        checks.extend(_check_fonts(doc))
        checks.append(_check_font_details(doc))
        checks.append(_check_images(doc, profile))
        checks.append(_check_rgb(doc))
        checks.append(_check_annotations(doc))
        checks.append(_check_page_size(doc))
        checks.append(_check_safe_margin(doc, profile, page_boxes))
        checks.append(_check_font_sizes(doc, profile))
        checks.append(_check_hairlines(doc, profile))
        checks.append(_check_total_ink(doc, profile))

    checks.extend(run_available_validators(data, filename))
    summary = _summary(checks)
    checks.append(_digital_press_summary(checks))

    return PreflightReport(
        filename=filename,
        size_bytes=len(data),
        pages=page_count,
        profile=PreflightProfileOut(
            bleed_mm=profile.bleed_mm,
            min_image_dpi=profile.min_image_dpi,
            require_trimbox=profile.require_trimbox,
            require_bleedbox=profile.require_bleedbox,
            require_output_intent=profile.require_output_intent,
            safe_margin_mm=profile.safe_margin_mm,
            min_font_size_pt=profile.min_font_size_pt,
            min_stroke_pt=profile.min_stroke_pt,
            max_total_ink=profile.max_total_ink,
        ),
        summary=summary,
        checks=checks,
        page_boxes=page_boxes,
    )
