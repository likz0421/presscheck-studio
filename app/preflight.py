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
import pymupdf as fitz

from .config import MM_PER_PT, PT_PER_MM, PreflightProfile, pt_to_mm
from .schemas import (
    CheckResult,
    PageBoxes,
    PreflightProfileOut,
    PreflightReport,
    PreflightSummary,
)

_XREF_RE = re.compile(rb"(\d+)\s+\d+\s+R")
_RGB_OP_RE = re.compile(rb"(?:[+-]?[\d.]+\s+){3}(?:rg|RG)\b")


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
    if not _contains(bleed, trim, tol) if bleed else False:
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
        for img in page.get_images(full=True):
            xref = img[0]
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
        for img in page.get_images(full=True):
            xref = int(img[0])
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
                stream = doc.xref_stream(xref) or b""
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
        with pikepdf.open(io.BytesIO(data)) as pdf:
            if pdf.is_encrypted:
                raise ValueError("PDF 已加密，请先解除密码保护")
            for page_no, page in enumerate(pdf.pages, start=1):
                boxes = _page_boxes(page, page_no)
                page_boxes.append(boxes)
                checks.extend(_check_geometry(boxes, profile))
            checks.append(_check_output_intent(pdf, profile))
            page_count = len(pdf.pages)
    except pikepdf.PdfError as exc:
        raise ValueError(f"无法解析 PDF：{exc}") from exc

    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，请先解除密码保护")
        checks.extend(_check_fonts(doc))
        checks.append(_check_images(doc, profile))
        checks.append(_check_rgb(doc))
        checks.append(_check_annotations(doc))
        checks.append(_check_page_size(doc))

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
        ),
        summary=_summary(checks),
        checks=checks,
        page_boxes=page_boxes,
    )
