"""TalkToSTEP 统一 Pydantic 数据契约（零 Web/LLM API 耦合）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class BoundingBoxModel(BaseModel):
    """CAD 毫米 Z-up 坐标系下的轴对齐包围盒。"""

    min_x: float
    min_y: float
    min_z: float
    max_x: float
    max_y: float
    max_z: float
    size_x: float
    size_y: float
    size_z: float
    center: tuple[float, float, float]


class GeometricElement(BaseModel):
    """STEP/IGES 模型中提取出的可锚定几何特征（平面或圆柱孔）。"""

    id: str = Field(..., description="唯一拓扑元素 ID，例如 plane_001 或 hole_001")
    kind: Literal["plane", "hole"] = Field(..., description="元素类型：平面或圆柱孔")
    face_index: int = Field(..., description="原始实体中的 Face 序号")
    center: tuple[float, float, float] = Field(..., description="几何中心坐标 (mm)")
    normal: tuple[float, float, float] = Field(..., description="平面法向量或圆柱轴线方向")
    area: float = Field(..., description="面积 (mm²)")
    bbox: BoundingBoxModel = Field(..., description="该特征的局部包围盒")
    # 平面专属字段
    width: float | None = Field(default=None, description="平面在局部第一轴向的跨度 (mm)")
    height: float | None = Field(default=None, description="平面在局部第二轴向的跨度 (mm)")
    # 圆柱孔专属字段
    diameter: float | None = Field(default=None, description="圆柱孔直径 (mm)")
    radius: float | None = Field(default=None, description="圆柱孔半径 (mm)")
    depth: float | None = Field(default=None, description="圆柱孔有效深度 (mm)")
    is_internal: bool | None = Field(default=None, description="是否为内孔表面")
    label: str = Field(default="", description="面向用户与 Agent 的中文摘要标签")


class StepInspectionResult(BaseModel):
    """STEP/IGES 只读导入与拓扑提取结果。"""

    source_filename: str
    coordinate_system: Literal["CAD_Z_UP_MM"] = "CAD_Z_UP_MM"
    solid_count: int
    total_face_count: int
    bbox: BoundingBoxModel
    planes: list[GeometricElement]
    holes: list[GeometricElement]
    element_map: dict[str, GeometricElement]
    glb_path: str | None = None


class ParametricSpec(BaseModel):
    """确定性参数化模板的参数契约（供快速生成基准支架/过渡板/法兰套）。"""

    part_name: str = Field(default="配套安装支架", description="配套零件名称")
    part_type: Literal["l_bracket", "adapter_plate", "flange_collar"] = Field(
        default="l_bracket",
        description="基础构型：L型支架 / 过渡板 / 法兰套",
    )
    thickness_mm: float = Field(default=8.0, gt=0.5, le=200.0, description="主体板厚 (mm)")
    flange_extension_mm: float = Field(default=60.0, ge=0.0, le=500.0, description="底板延伸长度 (mm)")
    extend_direction: Literal["-X", "+X", "-Y", "+Y", "-Z", "+Z"] = Field(
        default="-X",
        description="底板延伸方向（CAD Z-up 坐标系）",
    )
    clearance_mm: float = Field(default=0.2, ge=0.0, le=20.0, description="与原模型安装面的间隙/避让 (mm)")
    mount_hole_clearance_mm: float = Field(default=0.4, ge=0.0, le=5.0, description="安装过孔相对原孔径的直径余量 (mm)")
    base_slot_count: int = Field(default=2, ge=0, le=12, description="延伸底板上的安装孔/腰型孔数量")
    base_slot_diameter_mm: float = Field(default=6.6, gt=1.0, le=50.0, description="底板腰型孔宽度/直径 (mm)")
    base_slot_length_mm: float = Field(default=14.0, ge=0.0, le=100.0, description="腰型孔总长 (mm)")
    rib_thickness_mm: float = Field(default=5.0, ge=0.0, le=50.0, description="拐角加强筋厚度 (mm)，0 表示不加筋")
    fillet_radius_mm: float = Field(default=2.0, ge=0.0, le=20.0, description="外轮廓圆角半径 (mm)")
    extra_notes: str = Field(default="", description="补充加工与装配意图说明")


class InterferenceReport(BaseModel):
    """新零件与原 STEP 模型（或两零件间）的 OCCT 真实布尔干涉检查报告。"""

    has_interference: bool
    interference_volume_mm3: float
    interference_bbox: BoundingBoxModel | None = None
    tolerance_mm3: float = 1e-2
    summary: str


class PreviewArtifacts(BaseModel):
    """双输出可视化预览产物路径（静态多视角标注图 + 单文件离线 3D 交互 HTML）。"""

    static_svg_path: str
    static_png_path: str | None = None
    interactive_html_path: str


class PartRevisionRecord(BaseModel):
    """单次成功建模产出的完整版本快照。"""

    revision_id: str
    part_id: str
    part_name: str
    created_at: str
    builder: Literal["custom_code", "parametric_template"]
    selected_element_ids: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    code_path: str
    part_step_path: str
    part_glb_path: str
    assembly_step_path: str | None = None
    volume_mm3: float
    part_bbox: BoundingBoxModel
    interference: InterferenceReport
    previews: PreviewArtifacts | None = None


class DrawingRecord(BaseModel):
    """一次 2D 工程图导出记录。"""

    drawing_id: str
    revision_id: str
    title: str
    paper_size: Literal["A4", "A3"]
    scale_label: str
    created_at: str
    dxf_path: str
    svg_path: str
    pdf_path: str
    png_path: str | None = None
    bundle_zip_path: str | None = None
    dimensions_summary: dict[str, Any] = Field(default_factory=dict)
