"""印前检查阈值配置。所有几何量内部统一使用 pt，对外同时给出 mm。"""

from __future__ import annotations

from dataclasses import dataclass

PT_PER_MM = 72.0 / 25.4
MM_PER_PT = 25.4 / 72.0
MAX_UPLOAD_BYTES = 500 * 1024 * 1024


@dataclass(frozen=True)
class PreflightProfile:
    """一次检查所使用的规则参数。"""

    bleed_mm: float = 3.0
    min_image_dpi: float = 300.0
    require_trimbox: bool = True
    require_bleedbox: bool = True
    require_output_intent: bool = True
    box_tolerance_pt: float = 0.5
    safe_margin_mm: float = 3.0
    min_font_size_pt: float = 6.0
    min_stroke_pt: float = 0.25
    max_total_ink: float = 300.0

    @property
    def bleed_pt(self) -> float:
        return self.bleed_mm * PT_PER_MM

    @property
    def safe_margin_pt(self) -> float:
        return self.safe_margin_mm * PT_PER_MM


def pt_to_mm(value: float) -> float:
    return round(value * MM_PER_PT, 3)


def mm_to_pt(value: float) -> float:
    return value * PT_PER_MM
