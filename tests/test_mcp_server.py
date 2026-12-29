"""测试 TalkToSTEP stdio MCP Server 工具契约与四工具协同闭环。"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.core.sample_parts import generate_nema17_motor_step
from backend.mcp_server.server import (
    mcp,
    tool_build_part,
    tool_check_interference,
    tool_generate_drawing,
    tool_inspect_step,
)
from backend.models import EngineeringParams
from backend.services.llm_service import generate_parametric_template_code


@pytest.mark.asyncio
async def test_mcp_server_exposes_four_core_tools() -> None:
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "inspect_step",
        "build_part",
        "check_interference",
        "generate_drawing",
    }


def test_mcp_tools_end_to_end_pipeline(tmp_path: Path) -> None:
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    glb_path = tmp_path / "nema17.glb"

    insp = tool_inspect_step(str(step_path), export_glb_path=str(glb_path))
    assert len(insp["holes"]) == 4
    assert glb_path.exists()

    front_plane = next(
        p for p in insp["planes"] if p["normal"][2] > 0.95 and abs(p["center"][2] - 40.0) < 0.5
    )
    selected = [front_plane, *insp["holes"]]
    params = EngineeringParams(part_type="adapter_plate", thickness_mm=6.0).model_dump()

    built = tool_build_part(
        step_path=str(step_path),
        code=generate_parametric_template_code(),
        output_dir=str(tmp_path / "part"),
        selected_elements=selected,
        params=params,
    )
    assert built["success"] is True, built["error"]
    assert built["part_step_path"] is not None

    inter = tool_check_interference(str(step_path), built["part_step_path"])
    assert inter["has_interference"] is False

    draw = tool_generate_drawing(
        part_step_path=built["part_step_path"],
        output_dir=str(tmp_path / "draw"),
        title="MCP_Adapter_Plate",
        paper_size="A4",
    )
    assert Path(draw["dxf_path"]).exists()
    assert Path(draw["svg_path"]).exists()
    assert Path(draw["pdf_path"]).exists()
