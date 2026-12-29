"""AST 隔离沙箱、确定性参数化建模与 OCCT 真实布尔干涉检查测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HAS_BUILD123D = importlib.util.find_spec("build123d") is not None
pytestmark = pytest.mark.skipif(not HAS_BUILD123D, reason="需要安装 build123d (Python 3.11 .venv)")


def test_sandbox_build_and_interference_detection(tmp_path: Path) -> None:
    from talktostep.core.interference import check_step_interference, verify_part_geometry
    from talktostep.core.sample_parts import generate_nema17_motor_step
    from talktostep.core.sandbox import execute_build123d_in_sandbox
    from talktostep.core.step_inspector import inspect_step_file

    orig = generate_nema17_motor_step(tmp_path / "orig.step")
    insp = inspect_step_file(orig)

    # 1. 故意与电机本体重叠的零件 -> 必须报真实干涉
    collide_code = """
import build123d as b3d
with b3d.BuildPart() as bp:
    b3d.Box(20, 20, 20)
result = bp.part
"""
    sb_col = execute_build123d_in_sandbox(
        code=collide_code,
        original_step_path=orig,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "col",
    )
    assert sb_col.success is True
    assert sb_col.part_step_path is not None
    rep_col = check_step_interference(orig, sb_col.part_step_path)
    assert rep_col.has_interference is True
    assert rep_col.interference_volume_mm3 > 100.0

    # 2. 位于电机外部的安全块 -> 必须零干涉且 verify_part 通过
    clear_code = """
import build123d as b3d
with b3d.BuildPart() as bp:
    with b3d.Locations((80, 0, 20)):
        b3d.Box(20, 20, 20)
result = bp.part
"""
    sb_ok = execute_build123d_in_sandbox(
        code=clear_code,
        original_step_path=orig,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "ok",
    )
    assert sb_ok.success is True
    assert sb_ok.part_step_path is not None
    audit = verify_part_geometry(sb_ok.part_step_path, original_step_path=orig)
    assert audit["ok"] is True
    assert audit["interference"]["has_interference"] is False
