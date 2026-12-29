"""OCCT 真实布尔干涉检查与装配体 STEP 合并导出。"""

from __future__ import annotations

from pathlib import Path

import build123d as b3d

from backend.core.step_inspector import bbox_to_model, load_cad_shape
from backend.models import InterferenceReport


def _extract_solid_compound(shape: b3d.Shape) -> b3d.Shape:
    solids = list(shape.solids())
    if not solids:
        return shape
    if len(solids) == 1:
        return solids[0]
    return b3d.Compound(children=solids)


def _bboxes_disjoint(a: b3d.BoundBox, b: b3d.BoundBox, eps: float = 1e-5) -> bool:
    return (
        b.min.X - eps > a.max.X
        or a.min.X - eps > b.max.X
        or b.min.Y - eps > a.max.Y
        or a.min.Y - eps > b.max.Y
        or b.min.Z - eps > a.max.Z
        or a.min.Z - eps > b.max.Z
    )


def check_step_interference(
    original_step_path: Path,
    part_step_path: Path,
    tolerance_mm3: float = 1e-2,
) -> InterferenceReport:
    """调用 OCCT 布尔交集检查新零件与原模型是否存在真实体积干涉。"""
    original_shape = load_cad_shape(original_step_path)
    part_shape = load_cad_shape(part_step_path)

    orig_bb = original_shape.bounding_box()
    part_bb = part_shape.bounding_box()
    if _bboxes_disjoint(orig_bb, part_bb):
        return InterferenceReport(
            has_interference=False,
            interference_volume_mm3=0.0,
            interference_bbox=None,
            tolerance_mm3=tolerance_mm3,
            summary="布尔干涉检查通过：两实体包围盒分离，干涉体积 0.000 mm³。",
        )

    orig_solid = _extract_solid_compound(original_shape)
    part_solid = _extract_solid_compound(part_shape)

    try:
        common = orig_solid & part_solid
    except Exception as exc:
        return InterferenceReport(
            has_interference=True,
            interference_volume_mm3=-1.0,
            interference_bbox=None,
            tolerance_mm3=tolerance_mm3,
            summary=f"OCCT 布尔交集计算异常，按保守策略标记需人工复核: {exc}",
        )

    common_solids = list(common.solids()) if common is not None else []
    volume = sum(float(s.volume) for s in common_solids) if common_solids else 0.0
    volume = round(max(volume, 0.0), 4)

    if volume > tolerance_mm3:
        ibbox = bbox_to_model(common.bounding_box())
        return InterferenceReport(
            has_interference=True,
            interference_volume_mm3=volume,
            interference_bbox=ibbox,
            tolerance_mm3=tolerance_mm3,
            summary=(
                f"检测到真实实体干涉：重叠体积 {volume:.3f} mm³，"
                f"碰撞区范围 ({ibbox.size_x:.2f} × {ibbox.size_y:.2f} × {ibbox.size_z:.2f} mm)。"
                "建议增大装配间隙或调整延伸/避让孔尺寸。"
            ),
        )

    return InterferenceReport(
        has_interference=False,
        interference_volume_mm3=volume,
        interference_bbox=None,
        tolerance_mm3=tolerance_mm3,
        summary=f"布尔干涉检查通过：干涉体积 {volume:.4f} mm³（≤ 容差 {tolerance_mm3} mm³）。",
    )


def export_assembly_step(
    original_step_path: Path,
    part_step_path: Path,
    output_assembly_path: Path,
) -> Path:
    """将只读原模型与新生成零件以同坐标系装配体形式导出为单个 STEP 文件。"""
    original_shape = load_cad_shape(original_step_path)
    part_shape = load_cad_shape(part_step_path)

    original_shape.label = "Original_Reference_Model"
    part_shape.label = "Generated_Companion_Part"
    assembly = b3d.Compound(label="TalkToSTEP_Assembly", children=[original_shape, part_shape])

    output_assembly_path.parent.mkdir(parents=True, exist_ok=True)
    b3d.export_step(assembly, str(output_assembly_path))
    return output_assembly_path
