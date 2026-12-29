"""STEP/IGES 解析、特征提取、间距测量与区域查询测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HAS_BUILD123D = importlib.util.find_spec("build123d") is not None
pytestmark = pytest.mark.skipif(not HAS_BUILD123D, reason="需要安装 build123d (Python 3.11 .venv)")


def test_inspect_nema17_step_and_measure(tmp_path: Path) -> None:
    from talktostep.core.sample_parts import generate_nema17_motor_step
    from talktostep.core.step_inspector import inspect_step_file, measure_elements, query_elements_in_region

    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    glb_path = tmp_path / "nema17.glb"
    insp = inspect_step_file(step_path, export_glb_path=glb_path)

    assert insp.coordinate_system == "CAD_Z_UP_MM"
    assert len(insp.holes) == 4
    assert len(insp.planes) >= 4
    assert glb_path.is_file()

    # 测量前安装面四个孔的孔距
    m = measure_elements(insp.holes[0], insp.holes[1])
    assert m["is_parallel"] is True
    assert m["hole_pitch_mm"] > 20.0

    # 区域查询：Z > 30 的特征应包含全部 4 个前安装孔
    top_els = query_elements_in_region([*insp.planes, *insp.holes], {"min_z": 30.0})
    top_hole_ids = [e.id for e in top_els if e.kind == "hole"]
    assert len(top_hole_ids) == 4
