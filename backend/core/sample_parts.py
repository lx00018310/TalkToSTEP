"""内置标准工业件 STEP 样例生成器（用于零外部文件自测与快速演示）。"""

from __future__ import annotations

from pathlib import Path

import build123d as b3d


def generate_nema17_motor_step(output_path: Path) -> Path:
    """生成标准 NEMA17（42 步进电机）只读样例 STEP 文件（单位：mm，CAD Z-up）。

    关键尺寸（工业标准）：
    - 机身方形本体：42 × 42 × 40 mm，底面位于 Z = 0，前安装面位于 Z = 40
    - 四角倒斜角：3.0 mm
    - 前端定位止口凸台：Ø22 mm，高 2 mm（Z = 40..42）
    - 前端输出轴：Ø5 mm，突出 22 mm（Z = 42..64）
    - 前端安装螺纹孔：4 × Ø3.5 mm（M4 螺纹底孔，中心距 31 × 31 mm，深 8 mm）
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with b3d.BuildPart() as motor:
        # 机身主体（42 x 42 x 40，Z: 0 -> 40）
        with b3d.BuildSketch(b3d.Plane.XY):
            b3d.Rectangle(42.0, 42.0)
            b3d.chamfer(b3d.vertices(), length=3.0)
        b3d.extrude(amount=40.0)

        # 前端圆形定位止口（Ø22, Z: 40 -> 42）
        with b3d.BuildSketch(b3d.Plane.XY.offset(40.0)):
            b3d.Circle(11.0)
        b3d.extrude(amount=2.0)

        # 前端电机轴（Ø5, Z: 42 -> 64）
        with b3d.BuildSketch(b3d.Plane.XY.offset(42.0)):
            b3d.Circle(2.5)
        b3d.extrude(amount=22.0)

        # 4 个前端 M4 安装底孔（31 x 31 孔距，从 Z = 40 向下钻深 8 mm）
        with b3d.BuildSketch(b3d.Plane.XY.offset(40.0)), b3d.GridLocations(31.0, 31.0, 2, 2):
            b3d.Circle(1.75)
        b3d.extrude(amount=-8.0, mode=b3d.Mode.SUBTRACT)

    b3d.export_step(motor.part, str(output_path))
    return output_path


def generate_sample_step(sample_name: str, output_path: Path) -> Path:
    """按样例名称生成对应标准件 STEP 文件。"""
    if sample_name in {"nema17", "nema17_motor", "42_motor"}:
        return generate_nema17_motor_step(output_path)
    raise ValueError(f"不支持的内置样例名称: {sample_name}")
