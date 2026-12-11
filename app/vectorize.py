"""位图转矢量（SVG）引擎。

默认使用 VTracer（Rust + Python binding，MIT / Apache-2.0）：
- color / poster / photo：彩色聚类与曲线拟合。
- bw：黑白线条稿，速度最快、路径最干净。

不默认捆绑 GPL 许可的 Potrace；如需 Potrace CLI，可在外部自行安装后由调用方接入。
"""

from __future__ import annotations

import io
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import vtracer
from PIL import Image, ImageFilter, ImageStat

from .plugins.registry import run_cli

from .schemas import VectorizeOptionsOut, VectorizeResponse

_PRESETS = {"auto", "color", "bw", "poster", "photo"}
_MODES = {"pixel", "polygon", "spline"}
_ENGINES = {"vtracer", "potrace", "autotrace"}
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class VectorizeOptions:
    engine: str = "vtracer"
    preset: str = "color"
    mode: str | None = None
    filter_speckle: int | None = None
    color_precision: int | None = None
    layer_difference: int | None = None
    corner_threshold: int | None = None
    path_precision: int | None = None
    max_side: int = 2400
    threshold: int = 128
    enhance: bool = True
    background: str = "#ffffff"
    allowed_formats: tuple[str, ...] = field(
        default=("PNG", "JPEG", "WEBP", "BMP", "TIFF", "GIF")
    )

    def validate(self) -> None:
        if self.engine not in _ENGINES:
            raise ValueError(f"engine 必须是 {sorted(_ENGINES)} 之一")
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
            "threshold": (0, 255),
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


def _build_config(
    options: VectorizeOptions,
    preset: str | None = None,
) -> vtracer.Config:
    config = _base_config(preset or options.preset)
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
    if options.preset == "bw":
        config.binary_threshold = options.threshold
    return config


def _trace_with_cli(image: Image.Image, options: VectorizeOptions) -> str:
    """调用外部开源描摹引擎；仅黑白，结果仍为标准 SVG。"""
    with tempfile.TemporaryDirectory(prefix="presscheck-trace-") as tmp:
        tmp_dir = Path(tmp)
        svg_path = tmp_dir / "output.svg"
        if options.engine == "potrace":
            source = tmp_dir / "input.bmp"
            bw = image.convert("L").point(
                lambda value: 255 if value >= options.threshold else 0,
                mode="1",
            )
            bw.save(source, format="BMP")
            result = run_cli(
                "potrace",
                [str(source), "--svg", "-o", str(svg_path), "-a", "1.0"],
                timeout=90,
            )
        else:
            source = tmp_dir / "input.png"
            image.save(source, format="PNG")
            result = run_cli(
                "autotrace",
                [
                    "--output-format",
                    "svg",
                    "--output-file",
                    str(svg_path),
                    str(source),
                ],
                timeout=90,
            )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()[:1000]
            raise ValueError(
                f"{options.engine} 执行失败（{result.returncode}）：{detail}"
            )
        if not svg_path.exists():
            raise ValueError(f"{options.engine} 未生成 SVG 文件")
        return svg_path.read_text(encoding="utf-8", errors="replace")


def _hex_to_rgba(value: str) -> tuple[int, int, int, int]:
    r = int(value[1:3], 16)
    g = int(value[3:5], 16)
    b = int(value[5:7], 16)
    return (r, g, b, 255)


def _analyze_image(image: Image.Image) -> tuple[str, str]:
    """根据颜色数量与明暗分布自动选择更合适的预设。"""
    sample = image.copy()
    sample.thumbnail((160, 160), Image.Resampling.LANCZOS)
    rgb = sample.convert("RGB")
    quantized = rgb.quantize(colors=16).convert("RGB")
    colors = quantized.getcolors(maxcolors=100000) or []
    total = max(1, rgb.width * rgb.height)
    dominant_count = sum(1 for count, _color in colors if count / total >= 0.04)
    stat = ImageStat.Stat(rgb)
    contrast = sum(stat.stddev) / 3
    if dominant_count <= 2 and contrast < 35:
        return "bw", "识别为黑白线条图"
    if dominant_count <= 8:
        return "color", "识别为色块图形，使用彩色描摹"
    if dominant_count <= 12:
        return "poster", "识别为多色海报图形"
    if max(image.size) < 900:
        return "photo", "识别为低清照片，已启用放大与锐化增强"
    return "photo", "识别为连续色调照片"


def _preprocess_image(
    image: Image.Image,
    enhance: bool,
    preset: str,
) -> tuple[Image.Image, bool, str]:
    """低清照片先放大、轻度降噪与锐化，避免直接描摹出锯齿。"""
    if not enhance:
        return image, False, "未启用低清增强"
    longest = max(image.size)
    if longest >= 1600 and preset != "photo":
        return image, False, "原图尺寸充足，保持原样"
    scale = min(4.0, max(1.0, 1400.0 / max(longest, 1)))
    target = (
        max(1, int(image.width * scale)),
        max(1, int(image.height * scale)),
    )
    result = image.resize(target, Image.Resampling.LANCZOS)
    if preset == "photo":
        result = result.filter(ImageFilter.GaussianBlur(0.35))
        result = result.filter(
            ImageFilter.UnsharpMask(radius=1.4, percent=130, threshold=3)
        )
    return (
        result,
        True,
        f"已放大至 {target[0]}×{target[1]}，并做轻度降噪与锐化；"
        "矢量路径可无限放大，但原图不存在的细节无法凭空恢复。",
    )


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
            source_format = (opened.format or "").upper()
            if source_format and source_format not in options.allowed_formats:
                raise ValueError(
                    f"不支持的图片格式：{source_format}；"
                    f"支持 {', '.join(options.allowed_formats)}"
                )
            image = opened.convert("RGBA")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"无法读取图片：{exc}") from exc

    source_width, source_height = image.size
    if source_width < 1 or source_height < 1:
        raise ValueError("图片尺寸无效")

    # 透明像素会被某些描摹算法当作黑色，先合成到指定底色。
    background = Image.new("RGBA", image.size, _hex_to_rgba(options.background))
    background.alpha_composite(image)
    image = background

    if options.preset == "auto":
        detected_preset, detected_type = _analyze_image(image)
    else:
        detected_preset = options.preset
        detected_type = "按指定类型处理"
    image, enhanced, preprocess_note = _preprocess_image(
        image, options.enhance, detected_preset
    )

    if max(image.size) > options.max_side:
        image.thumbnail(
            (options.max_side, options.max_side),
            Image.Resampling.LANCZOS,
        )

    width, height = image.size
    try:
        if options.engine == "vtracer":
            config = _build_config(options, detected_preset)
            svg = vtracer.convert_pixels(image.tobytes(), width, height, config)
        else:
            svg = _trace_with_cli(image, options)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"{options.engine} 矢量化失败：{exc}") from exc

    svg_start = svg.find("<svg")
    if svg_start == -1:
        raise ValueError("矢量化引擎未返回有效 SVG")
    svg = svg[svg_start:]

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    metadata = VectorizeOptionsOut(
        engine=options.engine,
        preset=detected_preset,
        detected_type=detected_type,
        enhanced=enhanced,
        preprocess_note=preprocess_note,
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
        "engines": sorted(_ENGINES),
        "presets": sorted(_PRESETS),
        "enhance_default": True,
        "modes": sorted(_MODES),
        "default_max_side": 2400,
        "note": "VTracer 为内置默认引擎；Potrace/AutoTrace 需自行安装后通过 engine 参数选择。",
    }
