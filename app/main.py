"""PressCheck Studio API 与静态页面入口。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import PreflightProfile
from .preflight import run_preflight
from .schemas import PreflightReport, VectorizeResponse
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


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/engines", tags=["vectorize"])
async def get_engines() -> dict[str, object]:
    return engine_info()


@app.post("/api/preflight", response_model=PreflightReport, tags=["preflight"])
async def preflight(
    file: UploadFile = File(...),
    bleed_mm: str | None = Form("3"),
    min_dpi: str | None = Form("300"),
) -> PreflightReport:
    bleed = _parse_float(bleed_mm, "bleed_mm", 3.0, 0.0, 20.0)
    dpi = _parse_float(min_dpi, "min_dpi", 300.0, 72.0, 2400.0)
    data = await file.read()
    profile = PreflightProfile(bleed_mm=bleed, min_image_dpi=dpi)
    try:
        return await run_in_threadpool(
            run_preflight, data, file.filename or "upload.pdf", profile
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/vectorize", response_model=VectorizeResponse, tags=["vectorize"])
async def vectorize(
    file: UploadFile = File(...),
    preset: str = Form("color"),
    mode: str | None = Form(None),
    filter_speckle: str | None = Form(None),
    color_precision: str | None = Form(None),
    layer_difference: str | None = Form(None),
    corner_threshold: str | None = Form(None),
    path_precision: str | None = Form(None),
    max_side: str | None = Form("2400"),
    background: str = Form("#ffffff"),
) -> VectorizeResponse:
    options = VectorizeOptions(
        preset=preset,
        mode=mode or None,
        filter_speckle=_parse_int(filter_speckle, "filter_speckle"),
        color_precision=_parse_int(color_precision, "color_precision"),
        layer_difference=_parse_int(layer_difference, "layer_difference"),
        corner_threshold=_parse_int(corner_threshold, "corner_threshold"),
        path_precision=_parse_int(path_precision, "path_precision"),
        max_side=_parse_int(max_side, "max_side", 2400) or 2400,
        background=background,
    )
    data = await file.read()
    try:
        return await run_in_threadpool(vectorize_image, data, file.filename or "image", options)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(INDEX_FILE)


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
