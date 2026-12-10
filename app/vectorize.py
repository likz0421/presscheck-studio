"""位图转矢量（SVG）引擎。

默认使用 VTracer（Rust + Python binding，MIT / Apache-2.0）：
- color / poster / photo：彩色聚类与曲线拟合。
- bw：黑白线条稿，速度最快、路径最干净。

不默认捆绑 GPL 许可的 Potrace；如需 Potrace CLI，可在外部自行安装后由调用方接入。
"""

from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field

import vtracer
from PIL import Image

from .schemas import VectorizeOptionsOut, VectorizeResponse

_PRESETS = {"color", "bw", "poster", "photo"}
_MODES = {"pixel", "polygon", "spline"}
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class VectorizeOptions:
    preset: str = "color"
    mode: str | None = None
    filter_speckle: int | None = None
    color_precision: int | None = None
    layer_difference: int | None = None
    corner_threshold: int | None = None
    path_precision: int | None = None
    max_side: int = 2400
    background: str = "#ffffff"
    allowed_formats: tuple[str, ...] = field(
        default=("PNG", "JPEG", "WEBP", "BMP", "TIFF", "GIF")
    )

    def validate(self) -> None:
        if self.preset not in _PRESETS:
            raise ValueError(f"preset 必须是 {sorted(_PRESETS)} 之一")
        if self.mode is not None and self.mode not in _MODES:
            raise ValueError(f"mode 必须是 {sorted(_MODES)} 之一")
        if self.max_side < 64 or self.max_side > 6000:
            raise ValueError("max_side 必须在 64 到 6000 之间")
        if not _HEX_COLOR.match(self.background):
            raise ValueError("background 必须是 #RRGGBB 格式")
        ranges = {
            "filter_speckle": (0, 1000),
            "color_precision": (1, 8),
            "layer_difference": (0, 255),
            "corner_threshold": (0, 180),
            "path_precision": (0, 6),
        }
        for name, (low, high) in ranges.items():
            value = getattr(self, name)
            if value is not None and not (low <= value <= high):
                raise ValueError(f"{name} 必须在 {low} 到 {high} 之间")


def _base_config(preset: str) -> vtracer.Config:
    if preset == "bw":
        return vtracer.Config.bw()
    if preset == "poster":
        return vtracer.Config.poster()
    if preset == "photo":
        return vtracer.Config.photo()
    return vtracer.Config()


def _build_config(options: VectorizeOptions) -> vtracer.Config:
    config = _base_config(options.preset)
    overrides = {
        "mode": options.mode,
        "filter_speckle": options.filter_speckle,
        "color_precision": options.color_precision,
        "layer_difference": options.layer_difference,
        "corner_threshold": options.corner_threshold,
        "path_precision": options.path_precision,
    }
    for key, value in overrides.items():
        if value is not None:
            setattr(config, key, value)
    return config


def _hex_to_rgba(value: str) -> tuple[int, int, int, int]:
    r = int(value[1:3], 16)
    g = int(value[3:5], 16)
    b = int(value[5:7], 16)
    return (r, g, b, 255)


def vectorize_image(
    data: bytes,
    filename: str,
    options: VectorizeOptions | None = None,
) -> VectorizeResponse:
    """把图片字节流转换为 SVG。"""
    options = options or VectorizeOptions()
    options.validate()
    if not data:
        raise ValueError("文件为空")

    started = time.perf_counter()
    try:
        with Image.open(io.BytesIO(data)) as opened:
            image = opened.convert("RGBA")
    except Exception as exc:
        raise ValueError(f"无法读取图片：{exc}") from exc

    source_width, source_height = image.size
    if source_width < 1 or source_height < 1:
        raise ValueError("图片尺寸无效")

    # 透明像素会被某些描摹算法当作黑色，先合成到指定底色。
    background = Image.new("RGBA", image.size, _hex_to_rgba(options.background))
    background.alpha_composite(image)
    image = background

    if max(image.size) > options.max_side:
        image.thumbnail(
            (options.max_side, options.max_side),
            Image.Resampling.LANCZOS,
        )

    width, height = image.size
    config = _build_config(options)
    try:
        svg = vtracer.convert_pixels(image.tobytes(), width, height, config)
    except Exception as exc:
        raise ValueError(f"VTracer 矢量化失败：{exc}") from exc

    svg_start = svg.find("<svg")
    if svg_start == -1:
        raise ValueError("矢量化引擎未返回有效 SVG")
    svg = svg[svg_start:]

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    metadata = VectorizeOptionsOut(
        engine="vtracer",
        preset=options.preset,
        max_side=options.max_side,
        source_width=source_width,
        source_height=source_height,
        traced_width=width,
        traced_height=height,
        path_count=svg.count("<path"),
        svg_size_bytes=len(svg.encode("utf-8")),
        elapsed_ms=elapsed_ms,
    )
    return VectorizeResponse(svg=svg, metadata=metadata)


def engine_info() -> dict[str, object]:
    return {
        "engine": "vtracer",
        "version": getattr(vtracer, "__version__", "unknown"),
        "presets": sorted(_PRESETS),
        "modes": sorted(_MODES),
        "default_max_side": 2400,
        "note": "彩色与黑白均使用 VTracer；Potrace 可作为外部 CLI 备选，不随项目分发。",
    }
