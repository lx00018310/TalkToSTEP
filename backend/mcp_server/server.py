"""TalkToSTEP 标准 stdio MCP Server（基于 MCP Python SDK 2.x）。

暴露 4 个核心原子 CAD 工具：
- `inspect_step`: 只读导入 STEP/IGES，提取平面/圆柱孔精确坐标并可选导出逐面 GLB
- `build_part`: 在安全隔离沙箱中执行 build123d 代码并产出独立零件 STEP/GLB
- `check_interference`: 调用 OCCT 布尔交集检查新旧实体体积干涉
- `generate_drawing`: 基于 build123d HLR 投影与 ezdxf 生成 2D 工程图（DXF/SVG/PDF）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer

from backend.config import get_settings
from backend.core.drawing_gen import generate_2d_drawing
from backend.core.interference import check_step_interference
from backend.core.sandbox import execute_build123d_in_sandbox
from backend.core.step_inspector import inspect_step_file

mcp = MCPServer(
    name="talktostep",
    version="0.1.0",
    instructions=(
        "TalkToSTEP 无头 CAD 建模与出图工具集（CAD Z-up 毫米坐标系）。"
        "所有原始 STEP 文件严格只读；建议流程：inspect_step -> build_part -> check_interference -> generate_drawing。"
    ),
)


@mcp.tool(
    name="inspect_step",
    description="只读导入 STEP/IGES 模型，提取全部平面与圆柱孔精确毫米坐标，并可选导出逐面命名 GLB。",
)
def tool_inspect_step(
    step_path: str,
    export_glb_path: str | None = None,
) -> dict[str, Any]:
    """解析 STEP/IGES 拓扑特征。"""
    glb_target = Path(export_glb_path) if export_glb_path else None
    result = inspect_step_file(Path(step_path), export_glb_path=glb_target)
    return result.model_dump()


@mcp.tool(
    name="build_part",
    description="在 AST 白名单 + 独立子进程沙箱中执行 build123d 代码（要求最终赋值给 result），输出零件 STEP 与 GLB。",
)
def tool_build_part(
    step_path: str,
    code: str,
    output_dir: str,
    selected_elements: list[dict[str, Any]] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """沙箱构建配套结构件。"""
    settings = get_settings()
    src = Path(step_path)
    inspection = inspect_step_file(src, export_glb_path=None)
    res = execute_build123d_in_sandbox(
        code=code,
        original_step_path=src,
        model_bbox=inspection.bbox.model_dump(),
        selected_elements=selected_elements or [],
        params=params or {},
        output_dir=Path(output_dir),
        timeout_seconds=settings.sandbox_timeout_seconds,
    )
    return {
        "success": res.success,
        "duration_ms": res.duration_ms,
        "part_step_path": str(res.part_step_path) if res.part_step_path else None,
        "part_glb_path": str(res.part_glb_path) if res.part_glb_path else None,
        "part_bbox": res.part_bbox.model_dump() if res.part_bbox else None,
        "error": res.error,
    }


@mcp.tool(
    name="check_interference",
    description="使用 OCCT 布尔交集检查新生成零件与原 STEP 模型是否存在真实体积干涉。",
)
def tool_check_interference(
    original_step_path: str,
    part_step_path: str,
    tolerance_mm3: float = 1e-2,
) -> dict[str, Any]:
    """执行布尔干涉检查。"""
    report = check_step_interference(
        original_step_path=Path(original_step_path),
        part_step_path=Path(part_step_path),
        tolerance_mm3=tolerance_mm3,
    )
    return report.model_dump()


@mcp.tool(
    name="generate_drawing",
    description="基于 build123d HLR 投影与 ezdxf 生成标准三视图+等轴测 2D 工程图（DXF 1:1 / SVG / PDF）。",
)
def tool_generate_drawing(
    part_step_path: str,
    output_dir: str,
    title: str = "TalkToSTEP Companion Part",
    paper_size: Literal["A4", "A3"] = "A4",
) -> dict[str, Any]:
    """生成 2D 零件工程图。"""
    bundle = generate_2d_drawing(
        part_step_path=Path(part_step_path),
        output_dir=Path(output_dir),
        title=title,
        paper_size=paper_size,
    )
    return {
        "dxf_path": str(bundle.dxf_path),
        "svg_path": str(bundle.svg_path),
        "pdf_path": str(bundle.pdf_path),
        "paper_size": bundle.paper_size,
        "scale_label": bundle.scale_label,
        "dimensions_summary": bundle.dimensions_summary,
    }


def main() -> None:
    """stdio 模式启动 TalkToSTEP MCP Server。"""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
