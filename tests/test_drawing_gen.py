"""2D 工程图（DXF 1:1 / SVG / PDF / PNG）生成测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HAS_BUILD123D = importlib.util.find_spec("build123d") is not None
pytestmark = pytest.mark.skipif(not HAS_BUILD123D, reason="需要安装 build123d (Python 3.11 .venv)")


def test_generate_2d_drawing_outputs_all_formats(tmp_path: Path) -> None:
    from talktostep.core.drawing_gen import generate_2d_drawing
    from talktostep.core.sample_parts import generate_nema17_motor_step

    step_path = generate_nema17_motor_step(tmp_path / "motor.step")
    bundle = generate_2d_drawing(step_path, output_dir=tmp_path / "drw", title="NEMA17 样例图", paper_size="A4")

    assert bundle.dxf_path.is_file()
    assert bundle.svg_path.is_file()
    assert bundle.pdf_path.is_file()
    assert "<svg" in bundle.svg_content
    assert bundle.dimensions_summary["hole_count"] == 4
