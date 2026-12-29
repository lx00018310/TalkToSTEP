"""测试 STEP/IGES 解析、原模型只读性、逐面命名 GLB 与 Z-up 坐标系一致性。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
import trimesh

from backend.core.sample_parts import generate_nema17_motor_step
from backend.core.step_inspector import inspect_step_file


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_nema17_inspection_and_glb_coordinate_alignment(tmp_path: Path) -> None:
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    before_hash = _sha256(step_path)
    glb_path = tmp_path / "nema17.glb"

    result = inspect_step_file(step_path, export_glb_path=glb_path)

    # 1. 原模型严格只读
    assert _sha256(step_path) == before_hash
    assert result.coordinate_system == "CAD_Z_UP_MM"

    # 2. 包围盒精确匹配 NEMA17 工业标准尺寸 (42 x 42 x 64 mm)
    assert pytest.approx(result.bbox.size_x, abs=0.05) == 42.0
    assert pytest.approx(result.bbox.size_y, abs=0.05) == 42.0
    assert pytest.approx(result.bbox.size_z, abs=0.05) == 64.0

    # 3. 精确提取 4 个 Ø3.5 mm、深 8 mm、31x31 孔距的安装孔
    assert len(result.holes) == 4
    hole_xy = sorted((round(h.center[0], 1), round(h.center[1], 1)) for h in result.holes)
    assert hole_xy == [(-15.5, -15.5), (-15.5, 15.5), (15.5, -15.5), (15.5, 15.5)]
    for h in result.holes:
        assert pytest.approx(h.diameter, abs=0.05) == 3.5
        assert pytest.approx(h.depth, abs=0.05) == 8.0
        assert h.is_internal is True

    # 4. 校验 GLB 节点命名与 element_map 一致，且顶点包围盒零旋转错位
    assert glb_path.exists()
    scene = trimesh.load(str(glb_path), force="scene")
    node_names = set(scene.graph.nodes_geometry)
    for eid in result.element_map:
        assert eid in node_names, f"GLB 缺少拓扑节点 {eid}"

    glb_min, glb_max = scene.bounds
    expected_min = np.array([result.bbox.min_x, result.bbox.min_y, result.bbox.min_z])
    expected_max = np.array([result.bbox.max_x, result.bbox.max_y, result.bbox.max_z])
    assert np.allclose(glb_min, expected_min, atol=0.15)
    assert np.allclose(glb_max, expected_max, atol=0.15)


def test_unsupported_extension_raises(tmp_path: Path) -> None:
    bad_file = tmp_path / "dummy.obj"
    bad_file.write_text("v 0 0 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="不支持的模型格式"):
        inspect_step_file(bad_file)
