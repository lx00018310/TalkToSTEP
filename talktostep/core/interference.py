"""OCCT 真实布尔干涉检查、独立几何核验与多零件装配体 STEP 合并导出。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import build123d as b3d

from talktostep.core.step_inspector import bbox_to_model, load_cad_shape
from talktostep.models import InterferenceReport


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
    """调用 OCCT 布尔交集检查新零件与参考模型是否存在真实体积干涉。"""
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
    original_step_path: Path | None,
    part_step_paths: list[tuple[str, Path]] | Path,
    output_assembly_path: Path,
) -> Path:
    """将只读原模型与一个或多个生成零件以同坐标系装配体形式导出为单个 STEP 文件。"""
    children: list[b3d.Shape] = []
    if original_step_path is not None and Path(original_step_path).exists():
        orig = load_cad_shape(Path(original_step_path))
        orig.label = "Original_Reference_Model"
        children.append(orig)

    if isinstance(part_step_paths, Path):
        part_items = [("Generated_Part", part_step_paths)]
    else:
        part_items = part_step_paths

    for label, p_path in part_items:
        part_shape = load_cad_shape(Path(p_path))
        part_shape.label = label
        children.append(part_shape)

    if not children:
        raise ValueError("装配体至少需要一个有效 STEP 模型")

    assembly = b3d.Compound(label="TalkToSTEP_Assembly", children=children)
    output_assembly_path.parent.mkdir(parents=True, exist_ok=True)
    b3d.export_step(assembly, str(output_assembly_path))
    return output_assembly_path


def verify_part_geometry(
    part_step_path: Path,
    original_step_path: Path | None = None,
    tolerance_mm3: float = 1e-2,
) -> dict[str, Any]:
    """独立几何质量审查（实体有效性、体积、包围盒、与原模型干涉检查）。"""
    shape = load_cad_shape(part_step_path)
    solids = list(shape.solids())
    faces = list(shape.faces())
    volume = round(sum(float(s.volume) for s in solids), 4) if solids else 0.0
    bb = bbox_to_model(shape.bounding_box())

    checks: list[dict[str, Any]] = [
        {
            "id": "G01_SOLID_VALID",
            "status": "pass" if len(solids) >= 1 and volume > 1e-4 else "fail",
            "detail": f"包含 {len(solids)} 个实体，{len(faces)} 个几何面，总体积 {volume:.2f} mm³",
        },
        {
            "id": "G02_BBOX_FINITE",
            "status": "pass" if max(bb.size_x, bb.size_y, bb.size_z) > 0.1 else "fail",
            "detail": f"包围盒尺寸 {bb.size_x:.2f} × {bb.size_y:.2f} × {bb.size_z:.2f} mm",
        },
    ]

    interference_data: dict[str, Any] | None = None
    if original_step_path is not None and Path(original_step_path).exists():
        report = check_step_interference(original_step_path, part_step_path, tolerance_mm3=tolerance_mm3)
        interference_data = report.model_dump()
        checks.append(
            {
                "id": "G03_INTERFERENCE",
                "status": "fail" if report.has_interference else "pass",
                "detail": report.summary,
            }
        )
    else:
        checks.append(
            {
                "id": "G03_INTERFERENCE",
                "status": "unverified",
                "detail": "未提供参考原模型，跳过布尔干涉校验",
            }
        )

    passed = all(c["status"] == "pass" for c in checks if c["status"] != "unverified")
    return {
        "ok": passed,
        "solid_count": len(solids),
        "face_count": len(faces),
        "volume_mm3": volume,
        "bbox": bb.model_dump(),
        "interference": interference_data,
        "checks": checks,
    }
