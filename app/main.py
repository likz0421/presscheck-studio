"""PressCheck Studio API 与静态页面入口。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import delivery, operations
from .config import MAX_UPLOAD_BYTES, PreflightProfile
from .plugins import get_install_info, install_python_plugin, list_plugins
from .preflight import run_preflight
from .schemas import PluginOut, PreflightReport, VectorizeResponse
from .vectorize import VectorizeOptions, engine_info, vectorize_image

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
INDEX_FILE = STATIC_DIR / "index.html"

app = FastAPI(
    title="PressCheck Studio",
    description="印前检查与位图转矢量工具 API",
    version=__version__,
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


async def _read_upload(file: UploadFile) -> bytes:
    """统一上传上限，最大 500MB。"""
    try:
        file.file.seek(0, os.SEEK_END)
        size = file.file.tell()
        file.file.seek(0)
    except Exception:
        size = 0
    if size > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="文件超过 500MB 上限，请先拆分或压缩后再处理",
        )
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="文件超过 500MB 上限，请先拆分或压缩后再处理",
        )
    return data


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/engines", tags=["vectorize"])
async def get_engines() -> dict[str, object]:
    return engine_info()


@app.get("/api/plugins", response_model=list[PluginOut], tags=["plugins"])
async def get_plugins() -> list[PluginOut]:
    """返回 GitHub 印前开源生态清单与本机可用状态。"""
    return [PluginOut(**item) for item in list_plugins()]


@app.get("/api/plugins/install-info", tags=["plugins"])
async def plugin_install_info(plugin_id: str = Query(...)) -> dict[str, object]:
    try:
        return get_install_info(plugin_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/plugins/install", tags=["plugins"])
async def plugin_install(
    plugin_id: str = Form(...),
    mirror: str | None = Form(None),
) -> dict[str, object]:
    try:
        return await run_in_threadpool(install_python_plugin, plugin_id, mirror)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/preflight", response_model=PreflightReport, tags=["preflight"])
async def preflight(
    file: UploadFile = File(...),
    bleed_mm: str | None = Form("3"),
    min_dpi: str | None = Form("300"),
    safe_margin_mm: str | None = Form("3"),
    min_font_pt: str | None = Form("6"),
    min_stroke_pt: str | None = Form("0.25"),
    max_total_ink: str | None = Form("300"),
) -> PreflightReport:
    profile = PreflightProfile(
        bleed_mm=_parse_float(bleed_mm, "bleed_mm", 3.0, 0.0, 20.0),
        min_image_dpi=_parse_float(min_dpi, "min_dpi", 300.0, 72.0, 2400.0),
        safe_margin_mm=_parse_float(safe_margin_mm, "safe_margin_mm", 3.0, 0.0, 30.0),
        min_font_size_pt=_parse_float(min_font_pt, "min_font_pt", 6.0, 1.0, 72.0),
        min_stroke_pt=_parse_float(min_stroke_pt, "min_stroke_pt", 0.25, 0.01, 10.0),
        max_total_ink=_parse_float(max_total_ink, "max_total_ink", 300.0, 100.0, 400.0),
    )
    data = await _read_upload(file)
    try:
        return await run_in_threadpool(
            run_preflight, data, file.filename or "upload.pdf", profile
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _build_vectorize_options(
    engine: str,
    preset: str,
    mode: str | None,
    filter_speckle: str | None,
    color_precision: str | None,
    layer_difference: str | None,
    corner_threshold: str | None,
    path_precision: str | None,
    max_side: str | None,
    threshold: str | None,
    enhance: str | None,
    background: str,
) -> VectorizeOptions:
    parsed_max_side = _parse_int(max_side, "max_side", 2400)
    parsed_threshold = _parse_int(threshold, "threshold", 128)
    return VectorizeOptions(
        engine=engine,
        preset=preset,
        mode=mode or None,
        filter_speckle=_parse_int(filter_speckle, "filter_speckle"),
        color_precision=_parse_int(color_precision, "color_precision"),
        layer_difference=_parse_int(layer_difference, "layer_difference"),
        corner_threshold=_parse_int(corner_threshold, "corner_threshold"),
        path_precision=_parse_int(path_precision, "path_precision"),
        max_side=parsed_max_side if parsed_max_side is not None else 2400,
        threshold=parsed_threshold if parsed_threshold is not None else 128,
        enhance=_parse_bool(enhance, "enhance", True),
        background=background,
    )


async def _run_vectorize(
    data: bytes,
    filename: str,
    options: VectorizeOptions,
) -> VectorizeResponse:
    try:
        return await run_in_threadpool(vectorize_image, data, filename, options)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/vectorize", response_model=VectorizeResponse, tags=["vectorize"])
async def vectorize(
    file: UploadFile = File(...),
    engine: str = Form("vtracer"),
    preset: str = Form("auto"),
    mode: str | None = Form(None),
    filter_speckle: str | None = Form(None),
    color_precision: str | None = Form(None),
    layer_difference: str | None = Form(None),
    corner_threshold: str | None = Form(None),
    path_precision: str | None = Form(None),
    max_side: str | None = Form("2400"),
    threshold: str | None = Form("128"),
    enhance: str | None = Form("1"),
    background: str = Form("#ffffff"),
) -> VectorizeResponse:
    options = _build_vectorize_options(
        engine,
        preset,
        mode,
        filter_speckle,
        color_precision,
        layer_difference,
        corner_threshold,
        path_precision,
        max_side,
        threshold,
        enhance,
        background,
    )
    data = await _read_upload(file)
    return await _run_vectorize(data, file.filename or "image", options)


@app.post("/api/vectorize/file", tags=["vectorize"])
async def vectorize_file(
    file: UploadFile = File(...),
    engine: str = Form("vtracer"),
    preset: str = Form("auto"),
    mode: str | None = Form(None),
    filter_speckle: str | None = Form(None),
    color_precision: str | None = Form(None),
    layer_difference: str | None = Form(None),
    corner_threshold: str | None = Form(None),
    path_precision: str | None = Form(None),
    max_side: str | None = Form("2400"),
    threshold: str | None = Form("128"),
    enhance: str | None = Form("1"),
    background: str = Form("#ffffff"),
) -> Response:
    options = _build_vectorize_options(
        engine,
        preset,
        mode,
        filter_speckle,
        color_precision,
        layer_difference,
        corner_threshold,
        path_precision,
        max_side,
        threshold,
        enhance,
        background,
    )
    data = await _read_upload(file)
    result = await _run_vectorize(data, file.filename or "image", options)
    name = (file.filename or "vector").rsplit(".", 1)[0] + ".svg"
    return Response(
        content=result.svg,
        media_type="image/svg+xml; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{quote(name)}"'},
    )


@app.post("/api/delivery/image-to-pdf", tags=["delivery"])
async def image_to_print_pdf(
    file: UploadFile = File(...),
    dpi: str = Form("300"),
    bleed_mm: str = Form("3"),
    cmyk: str = Form("0"),
) -> Response:
    dpi_value = _parse_float(dpi, "dpi", 300.0, 72.0, 1200.0)
    bleed_value = _parse_float(bleed_mm, "bleed_mm", 3.0, 0.0, 20.0)
    use_cmyk = _parse_bool(cmyk, "cmyk", False)
    data = await _read_upload(file)
    try:
        output, report = await run_in_threadpool(
            delivery.image_to_print_pdf, data, dpi_value, bleed_value, use_cmyk
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = (file.filename or "印刷文件").rsplit(".", 1)[0] + "_印刷.pdf"
    header_report = quote(json.dumps(report, ensure_ascii=False))
    return Response(
        content=output,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{quote(name)}"',
            "X-Delivery-Report": header_report,
        },
    )


@app.post("/api/pdf/rotate", tags=["operations"])
async def rotate_pdf(
    file: UploadFile = File(...),
    pages: str | None = Form(None),
    angle: str = Form("90"),
) -> Response:
    page_set: set[int] | None = None
    if pages and pages.strip():
        try:
            page_set = {int(part.strip()) for part in pages.split(",") if part.strip()}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="pages 必须是逗号分隔的页码") from exc
    try:
        rotation = int(angle)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="angle 必须是整数") from exc
    data = await _read_upload(file)
    try:
        output = await run_in_threadpool(
            operations.rotate_pdf, data, page_set, rotation
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = (file.filename or "document").rsplit(".", 1)[0] + "_rotated.pdf"
    return Response(
        content=output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{quote(name)}"'},
    )


@app.post("/api/image/to-pdf", tags=["operations"])
async def image_to_pdf(file: UploadFile = File(...)) -> Response:
    data = await _read_upload(file)
    try:
        output = await run_in_threadpool(
            operations.image_to_pdf, data, file.filename or "image"
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = (file.filename or "image").rsplit(".", 1)[0] + ".pdf"
    return Response(
        content=output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{quote(name)}"'},
    )


@app.post("/api/svg/to-pdf", tags=["operations"])
async def svg_to_pdf(file: UploadFile = File(...)) -> Response:
    data = await _read_upload(file)
    try:
        svg = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="SVG 必须是 UTF-8 文本") from exc
    try:
        output = await run_in_threadpool(operations.svg_to_pdf, svg)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = (file.filename or "vector").rsplit(".", 1)[0] + ".pdf"
    return Response(
        content=output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{quote(name)}"'},
    )


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(INDEX_FILE)


def _parse_bool(
    value: str | None,
    name: str,
    default: bool,
) -> bool:
    if value is None or str(value).strip() == "":
        return default
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on", "是", "开"}:
        return True
    if normalized in {"0", "false", "no", "off", "否", "关"}:
        return False
    raise HTTPException(status_code=422, detail=f"{name} 必须是是或否")


def _parse_int(
    value: str | None,
    name: str,
    default: int | None = None,
) -> int | None:
    if value is None or str(value).strip() == "":
        return default
    try:
        return int(str(value).strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{name} 必须是整数") from exc


def _parse_float(
    value: str | None,
    name: str,
    default: float,
    low: float,
    high: float,
) -> float:
    if value is None or str(value).strip() == "":
        return default
    try:
        parsed = float(str(value).strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{name} 必须是数字") from exc
    if not low <= parsed <= high:
        raise HTTPException(status_code=422, detail=f"{name} 必须在 {low} 到 {high} 之间")
    return parsed
