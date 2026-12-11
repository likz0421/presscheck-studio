"""API 响应模型。"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class CheckStatus(str):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    INFO = "info"


class CheckSeverity(str):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class CheckResult(BaseModel):
    id: str
    title: str
    status: str
    severity: str
    page: Optional[int] = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    fix: Optional[str] = None


class PageBoxes(BaseModel):
    page: int
    media: list[float]
    crop: list[float]
    trim: Optional[list[float]] = None
    bleed: Optional[list[float]] = None
    art: Optional[list[float]] = None
    rotation: int = 0
    size_mm: dict[str, float] = Field(default_factory=dict)


class PreflightSummary(BaseModel):
    passed: bool
    score: int
    errors: int
    warnings: int
    infos: int


class PreflightProfileOut(BaseModel):
    bleed_mm: float
    min_image_dpi: float
    require_trimbox: bool
    require_bleedbox: bool
    require_output_intent: bool
    safe_margin_mm: float
    min_font_size_pt: float
    min_stroke_pt: float
    max_total_ink: float


class PreflightReport(BaseModel):
    filename: str
    size_bytes: int
    pages: int
    profile: PreflightProfileOut
    summary: PreflightSummary
    checks: list[CheckResult]
    page_boxes: list[PageBoxes]


class VectorizeOptionsOut(BaseModel):
    engine: str
    preset: str
    detected_type: str
    enhanced: bool
    preprocess_note: str
    max_side: int
    source_width: int
    source_height: int
    traced_width: int
    traced_height: int
    path_count: int
    svg_size_bytes: int
    elapsed_ms: int


class VectorizeResponse(BaseModel):
    svg: str
    metadata: VectorizeOptionsOut


class PluginOut(BaseModel):
    id: str
    name: str
    repo: str
    license: str
    category: str
    capability: str
    integration: str
    kind: str
    note: str = ""
    available: bool
    version: str = ""
    status: str
