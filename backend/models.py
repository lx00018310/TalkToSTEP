"""TalkToSTEP 前后端统一 Pydantic 数据契约。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class BoundingBoxModel(BaseModel):
    """CAD 毫米坐标系下的轴对齐包围盒。"""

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
    """STEP 模型中提取出的可点选几何特征（平面或圆柱孔）。"""

    id: str = Field(..., description="唯一拓扑元素 ID，例如 plane_001 或 hole_001")
    kind: Literal["plane", "hole"] = Field(..., description="元素类型：平面或圆柱孔")
    face_index: int = Field(..., description="原始实体中的 Face 序号")
    center: tuple[float, float, float] = Field(..., description="几何中心坐标 (mm)")
    normal: tuple[float, float, float] = Field(..., description="平面法向量或圆柱轴线方向")
    area: float = Field(..., description="面积 (mm²)")
    bbox: BoundingBoxModel = Field(..., description="该面的局部包围盒")
    # 平面专属字段
    width: float | None = Field(default=None, description="平面在局部第一轴向的跨度 (mm)")
    height: float | None = Field(default=None, description="平面在局部第二轴向的跨度 (mm)")
    # 圆柱孔专属字段
    diameter: float | None = Field(default=None, description="圆柱孔直径 (mm)")
    radius: float | None = Field(default=None, description="圆柱孔半径 (mm)")
    depth: float | None = Field(default=None, description="圆柱孔有效深度 (mm)")
    is_internal: bool | None = Field(default=None, description="是否为内孔表面（True 表示孔，False 表示外圆柱）")
    label: str = Field(default="", description="面向用户展示的中文摘要标签")


class StepInspectionResult(BaseModel):
    """STEP/IGES 导入与拓扑提取结果。"""

    source_filename: str
    coordinate_system: Literal["CAD_Z_UP_MM"] = "CAD_Z_UP_MM"
    solid_count: int
    total_face_count: int
    bbox: BoundingBoxModel
    planes: list[GeometricElement]
    holes: list[GeometricElement]
    element_map: dict[str, GeometricElement]
    glb_path: str | None = None


class SessionCreateResponse(BaseModel):
    """创建会话（导入 STEP 或加载内置样例）后的响应。"""

    session_id: str
    source_filename: str
    glb_url: str
    inspection: StepInspectionResult
    llm_configured: bool
    asr_enabled: bool


class EngineeringParams(BaseModel):
    """AI 解析或用户确认的结构化工程参数 JSON。"""

    part_name: str = Field(default="配套安装支架", description="配套零件名称")
    part_type: Literal["l_bracket", "adapter_plate", "flange_collar", "custom"] = Field(
        default="l_bracket",
        description="基础构型：L型支架 / 过渡板 / 法兰套 / 自定义",
    )
    thickness_mm: float = Field(default=8.0, gt=0.5, le=200.0, description="主体板厚 (mm)")
    flange_extension_mm: float = Field(default=60.0, ge=0.0, le=500.0, description="底板延伸长度 (mm)")
    extend_direction: Literal["-X", "+X", "-Y", "+Y", "-Z", "+Z"] = Field(
        default="-X",
        description="底板延伸方向（CAD Z-up 坐标系）",
    )
    clearance_mm: float = Field(default=0.2, ge=0.0, le=20.0, description="与原模型安装面的间隙/避让 (mm)")
    mount_hole_clearance_mm: float = Field(default=0.4, ge=0.0, le=5.0, description="安装过孔相对原孔径的单边/直径余量 (mm)")
    base_slot_count: int = Field(default=2, ge=0, le=12, description="延伸底板上的安装孔/腰型孔数量")
    base_slot_diameter_mm: float = Field(default=6.6, gt=1.0, le=50.0, description="底板腰型孔宽度/直径 (mm)，如 M6 过孔取 6.6")
    base_slot_length_mm: float = Field(default=14.0, ge=0.0, le=100.0, description="腰型孔总长 (mm)，等于直径时退化为圆孔")
    rib_thickness_mm: float = Field(default=5.0, ge=0.0, le=50.0, description="拐角加强筋厚度 (mm)，0 表示不加筋")
    fillet_radius_mm: float = Field(default=2.0, ge=0.0, le=20.0, description="外轮廓圆角半径 (mm)")
    extra_notes: str = Field(default="", description="补充加工与装配意图说明")
    design_mode: Literal["llm", "parametric_template"] = Field(
        default="parametric_template",
        description="生成引擎模式：llm（大模型编写 build123d 代码）或 parametric_template（确定性参数化模板）",
    )


class PlanRequest(BaseModel):
    """自然语言/语音描述解析为工程参数的请求。"""

    prompt: str = Field(..., min_length=1, description="用户自然语言或语音转写后的描述")
    selected_element_ids: list[str] = Field(default_factory=list, description="用户在 3D 视图中选中的面/孔 ID")
    prefer_mode: Literal["auto", "llm", "parametric_template"] = Field(
        default="auto",
        description="规划模式：auto 优先使用已配置的 LLM，否则回退为明确标注的参数化模板解析",
    )


class PlanResponse(BaseModel):
    """工程参数解析响应。"""

    mode_used: Literal["llm", "parametric_template"]
    params: EngineeringParams
    reasoning: str
    selected_elements: list[GeometricElement]
    warnings: list[str] = Field(default_factory=list)


class GenerateRequest(BaseModel):
    """用户确认参数后触发建模生成的请求。"""

    prompt: str = Field(default="", description="原始设计描述")
    selected_element_ids: list[str] = Field(default_factory=list)
    params: EngineeringParams
    custom_code: str | None = Field(
        default=None,
        description="可选：用户直接微调后的 build123d Python 脚本（跳过代码生成直接沙箱编译）",
    )


class InterferenceReport(BaseModel):
    """新零件与原 STEP 模型的 OCCT 布尔干涉检查报告。"""

    has_interference: bool
    interference_volume_mm3: float
    interference_bbox: BoundingBoxModel | None = None
    tolerance_mm3: float = 1e-3
    summary: str


class AttemptLog(BaseModel):
    """单次沙箱执行或自愈尝试记录。"""

    attempt: int
    success: bool
    error: str | None = None
    duration_ms: int


class VersionRecord(BaseModel):
    """单次成功建模产出的完整版本快照。"""

    version_id: str
    created_at: str
    mode_used: Literal["llm", "parametric_template", "custom_code"]
    prompt: str
    selected_element_ids: list[str]
    params: EngineeringParams
    code: str
    part_glb_url: str
    part_step_url: str
    assembly_step_url: str | None = None
    part_bbox: BoundingBoxModel
    interference: InterferenceReport
    attempts: list[AttemptLog] = Field(default_factory=list)


class DrawingExportRequest(BaseModel):
    """2D 工程图与 3D 打包导出请求。"""

    title: str | None = None
    paper_size: Literal["A4", "A3"] = "A4"


class DrawingExportResponse(BaseModel):
    """2D 工程图及 3D 模型导出结果。"""

    version_id: str
    paper_size: Literal["A4", "A3"]
    scale_label: str
    svg_url: str
    dxf_url: str
    pdf_url: str
    part_step_url: str
    assembly_step_url: str
    bundle_zip_url: str
    svg_content: str
    dimensions_summary: dict[str, Any]


class AsrResponse(BaseModel):
    """后端离线 ASR 转写响应。"""

    text: str
    language: str | None = None
    engine: str
