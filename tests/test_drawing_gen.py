"""测试 build123d HLR 投影与 ezdxf / SVG / PDF 自动 2D 工程图输出。"""

from __future__ import annotations

from pathlib import Path

import ezdxf

from backend.core.drawing_gen import generate_2d_drawing
from backend.core.sample_parts import generate_nema17_motor_step
from backend.core.sandbox import execute_build123d_in_sandbox
from backend.core.step_inspector import inspect_step_file
from backend.models import EngineeringParams
from backend.services.llm_service import generate_parametric_template_code


def test_generate_2d_drawing_outputs_valid_dxf_svg_pdf(tmp_path: Path) -> None:
    motor_step = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(motor_step)
    front_plane = next(
        p for p in insp.planes if p.normal[2] > 0.95 and abs(p.center[2] - 40.0) < 0.5
    )
    selected = [front_plane.model_dump(), *[h.model_dump() for h in insp.holes]]
    params = EngineeringParams(part_type="l_bracket", thickness_mm=8.0, flange_extension_mm=60.0)

    sbx = execute_build123d_in_sandbox(
        code=generate_parametric_template_code(),
        original_step_path=motor_step,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=selected,
        params=params.model_dump(),
        output_dir=tmp_path / "part",
    )
    assert sbx.success and sbx.part_step_path is not None

    bundle = generate_2d_drawing(
        part_step_path=sbx.part_step_path,
        output_dir=tmp_path / "drawing",
        title="NEMA17 L-Bracket",
        paper_size="A4",
    )

    assert bundle.dxf_path.exists()
    assert bundle.svg_path.exists()
    assert bundle.pdf_path.exists()

    # 1. 使用 ezdxf 读回检验图层、单位（mm）与实际轮廓线实体
    doc = ezdxf.readfile(str(bundle.dxf_path))
    assert doc.header["$INSUNITS"] == 4
    for layer_name in ("VISIBLE", "HIDDEN", "DIM", "BORDER"):
        assert layer_name in doc.layers

    msp = doc.modelspace()
    visible_entities = [e for e in msp if e.dxf.layer == "VISIBLE"]
    border_entities = [e for e in msp if e.dxf.layer == "BORDER"]
    assert len(visible_entities) >= 12
    assert len(border_entities) >= 4

    # 2. 检验 SVG 结构与尺寸摘要
    assert "<svg" in bundle.svg_content
    assert "FRONT" in bundle.svg_content
    assert bundle.dimensions_summary["size_x_mm"] > 40.0
    assert bundle.dimensions_summary["hole_count"] >= 4

    # 3. 检验 PDF 矢量头与文件体积
    pdf_bytes = bundle.pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500
