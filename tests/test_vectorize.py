from __future__ import annotations

import io

import pytest
from PIL import Image

from app.vectorize import VectorizeOptions, vectorize_image


def test_raster_becomes_svg(vector_png_bytes):
    result = vectorize_image(
        vector_png_bytes,
        "logo.png",
        VectorizeOptions(preset="color", max_side=800),
    )
    assert result.svg.lstrip().startswith("<svg")
    assert result.metadata.path_count > 0
    assert result.metadata.source_width == 240
    assert result.metadata.traced_width <= 800


def test_auto_preset_reports_detected_type(vector_png_bytes):
    result = vectorize_image(
        vector_png_bytes, "logo.png", VectorizeOptions(preset="auto")
    )
    assert result.metadata.preset == "color"
    assert result.metadata.detected_type
    assert isinstance(result.metadata.enhanced, bool)


def test_bw_preset_uses_vtracer(vector_png_bytes):
    result = vectorize_image(vector_png_bytes, "line.png", VectorizeOptions(preset="bw"))
    assert result.metadata.engine == "vtracer"
    assert result.metadata.preset == "bw"
    assert "<path" in result.svg


def test_invalid_preset_is_rejected(vector_png_bytes):
    with pytest.raises(ValueError, match="preset"):
        vectorize_image(vector_png_bytes, "x.png", VectorizeOptions(preset="unknown"))


def test_invalid_image_bytes():
    with pytest.raises(ValueError, match="图片"):
        vectorize_image(b"not an image", "x.png")


def test_unsupported_image_format_is_rejected():
    image = Image.new("RGB", (32, 32), (255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="ICO")
    with pytest.raises(ValueError, match="不支持的图片格式"):
        vectorize_image(buffer.getvalue(), "icon.ico")
