from __future__ import annotations

import pytest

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
