"""工程意图解析、确定性参数化模板生成与 OpenAI-compatible 大模型自愈编排服务。"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from backend.config import Settings
from backend.core.sandbox import SandboxResult, execute_build123d_in_sandbox
from backend.mcp_server.prompts import (
    CODEGEN_SYSTEM_PROMPT,
    PLAN_SYSTEM_PROMPT,
    build_codegen_user_message,
    build_plan_user_message,
    build_retry_user_message,
)
from backend.models import AttemptLog, EngineeringParams, GeometricElement, PlanResponse

ProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]


def _extract_json_block(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _extract_python_block(raw: str) -> str:
    text = raw.strip()
    fenced = re.search(r"```(?:python|py)?\s*(.*?)```", text, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    return text


def _parse_params_heuristically(
    prompt: str,
    selected_elements: list[GeometricElement],
) -> tuple[EngineeringParams, str]:
    """基于规则解析中文/英文机械设计描述为结构化工程参数（确定性模板模式，非 LLM）。"""
    text = prompt.strip()
    lower = text.lower()

    # 1. 构型识别
    if any(k in lower for k in ["过渡板", "转接板", "垫板", "adapter", "plate"]) and "l型" not in lower and "l形" not in lower and "支架" not in lower:
        part_type = "adapter_plate"
        part_name = "配套过渡转接板"
    elif any(k in lower for k in ["法兰", "套筒", "套板", "collar", "flange"]):
        part_type = "flange_collar"
        part_name = "配套法兰固定套板"
    else:
        part_type = "l_bracket"
        part_name = "L 型安装支架"

    # 2. 板厚提取（如 8mm厚 / 厚8mm / 厚度10）
    thickness = 8.0
    m_thick = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*厚|厚(?:度)?\s*(\d+(?:\.\d+)?)", text)
    if m_thick:
        thickness = float(m_thick.group(1) or m_thick.group(2))

    # 3. 延伸长度（如 延伸60mm / 伸出50）
    extension = 60.0 if part_type == "l_bracket" else 0.0
    m_ext = re.search(r"(?:延伸|伸出|长度|底板长)\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?", text)
    if m_ext:
        extension = float(m_ext.group(1))

    # 4. 延伸方向
    extend_dir = "-X"
    if re.search(r"\+x|往右|向右|右侧", lower):
        extend_dir = "+X"
    elif re.search(r"-x|往左|向左|左侧", lower):
        extend_dir = "-X"
    elif re.search(r"\+y|往后|向后|后侧", lower):
        extend_dir = "+Y"
    elif re.search(r"-y|往前|向前|前侧", lower):
        extend_dir = "-Y"
    elif re.search(r"\+z|往上|向上", lower):
        extend_dir = "+Z"
    elif re.search(r"-z|往下|向下", lower):
        extend_dir = "-Z"

    # 5. 底板孔/腰型孔数量与 M 规格
    slot_count = 2 if part_type == "l_bracket" else 0
    cn_num_map = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "六": 6}
    m_slot_cnt = re.search(r"([1-9]|一|二|两|三|四|六)\s*个\s*(?:M\d+\s*)?(?:腰型孔|腰形孔|长圆孔|安装孔|底板孔)", text, flags=re.IGNORECASE)
    if m_slot_cnt:
        raw_cnt = m_slot_cnt.group(1)
        slot_count = cn_num_map.get(raw_cnt, int(raw_cnt) if raw_cnt.isdigit() else 2)

    slot_dia = 6.6
    m_metric = re.search(r"M(\d+(?:\.\d+)?)\s*(?:腰型孔|腰形孔|长圆孔|过孔|孔)", text, flags=re.IGNORECASE)
    if m_metric:
        nominal = float(m_metric.group(1))
        # 标准机械通孔直径表近似
        slot_dia = round(nominal + (0.6 if nominal >= 5 else 0.5), 2)

    slot_len = round(slot_dia * 2.2, 1) if any(k in text for k in ["腰型", "腰形", "长圆", "slot"]) else slot_dia

    # 6. 加强筋厚度
    rib_thickness = 5.0 if (part_type == "l_bracket" and "无筋" not in text and "不加筋" not in text) else 0.0
    m_rib = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*(?:的)?\s*加强筋|加强筋\s*(\d+(?:\.\d+)?)", text)
    if m_rib:
        rib_thickness = float(m_rib.group(1) or m_rib.group(2))
    elif any(k in text for k in ["不加加强筋", "不要加强筋", "无加强筋"]):
        rib_thickness = 0.0

    # 7. 圆角
    fillet = 2.0
    m_fillet = re.search(r"(?:圆角|倒角|R)\s*(\d+(?:\.\d+)?)", text, flags=re.IGNORECASE)
    if m_fillet:
        fillet = min(float(m_fillet.group(1)), max(1.0, thickness * 0.4))

    planes = [e for e in selected_elements if e.kind == "plane"]
    holes = [e for e in selected_elements if e.kind == "hole"]
    reasoning = (
        f"按确定性参数化模板解析需求：识别构型为 `{part_type}`，"
        f"已锚定 {len(planes)} 个基准平面与 {len(holes)} 个安装孔；"
        f"提取板厚 {thickness} mm、延伸 {extension} mm（方向 {extend_dir}）、"
        f"底板孔 {slot_count}×Ø{slot_dia} mm、加强筋 {rib_thickness} mm。"
    )

    params = EngineeringParams(
        part_name=part_name,
        part_type=part_type,
        thickness_mm=max(1.0, min(thickness, 100.0)),
        flange_extension_mm=max(0.0, min(extension, 400.0)),
        extend_direction=extend_dir,
        clearance_mm=0.2,
        mount_hole_clearance_mm=0.5,
        base_slot_count=slot_count,
        base_slot_diameter_mm=slot_dia,
        base_slot_length_mm=slot_len,
        rib_thickness_mm=rib_thickness,
        fillet_radius_mm=fillet,
        extra_notes=text,
        design_mode="parametric_template",
    )
    return params, reasoning


def generate_parametric_template_code() -> str:
    """生成一段通用、基于选中几何上下文的确定性 build123d 建模代码。

    特点：
    - 严格读取 `SELECTED_ELEMENTS`、`MODEL_BBOX`、`PARAMS` 中的真实 CAD 毫米 Z-up 坐标；
    - 适用于任意安装面法向量，保证配套件向原模型外侧生长并自动避让中心轴/凸台；
    - 支持 `l_bracket`（L 型支架 + 腰型孔 + 两侧防干涉三角形加强筋）、`adapter_plate`（过渡板）与 `flange_collar`（法兰套板）。
    """
    return '''import math
import numpy as np
import build123d as b3d

# 读取沙箱注入的精确几何上下文（CAD Z-up 毫米坐标系）
planes = [e for e in SELECTED_ELEMENTS if e.get("kind") == "plane"]
holes = [e for e in SELECTED_ELEMENTS if e.get("kind") == "hole"]
bbox = MODEL_BBOX
p = PARAMS

thickness = float(p.get("thickness_mm", 8.0))
flange_ext = float(p.get("flange_extension_mm", 60.0))
clearance = float(p.get("clearance_mm", 0.2))
hole_clear = float(p.get("mount_hole_clearance_mm", 0.5))
slot_count = int(p.get("base_slot_count", 2))
slot_dia = float(p.get("base_slot_diameter_mm", 6.6))
slot_len = float(p.get("base_slot_length_mm", 14.0))
rib_t = float(p.get("rib_thickness_mm", 5.0))
fillet_r = float(p.get("fillet_radius_mm", 2.0))
part_type = str(p.get("part_type", "l_bracket"))
extend_dir_key = str(p.get("extend_direction", "-X"))

dir_map = {
    "+X": np.array([1.0, 0.0, 0.0]),
    "-X": np.array([-1.0, 0.0, 0.0]),
    "+Y": np.array([0.0, 1.0, 0.0]),
    "-Y": np.array([0.0, -1.0, 0.0]),
    "+Z": np.array([0.0, 0.0, 1.0]),
    "-Z": np.array([0.0, 0.0, -1.0]),
}

# 1. 确定安装基准面中心与外法向量 n
model_center = np.array(bbox["center"], dtype=float)
if planes:
    base_plane = max(planes, key=lambda item: float(item.get("area", 0.0)))
    plane_pt = np.array(base_plane["center"], dtype=float)
    n_vec = np.array(base_plane["normal"], dtype=float)
else:
    # 未显式选平面时，默认锚定模型顶面 (+Z)
    plane_pt = np.array([bbox["center"][0], bbox["center"][1], bbox["max_z"]], dtype=float)
    n_vec = np.array([0.0, 0.0, 1.0], dtype=float)

n_vec = n_vec / (np.linalg.norm(n_vec) + 1e-12)
# 若法向量指向模型内部，翻转使其朝向外侧，避免与原实体干涉
if np.dot(plane_pt - model_center, n_vec) < -1e-4:
    n_vec = -n_vec

# 2. 构造与 n_vec 严格正交的局部右手坐标系 (u_vec=延伸方向, v_vec=横向, n_vec=安装面法向)
cand_e = dir_map.get(extend_dir_key, np.array([-1.0, 0.0, 0.0]))
u_vec = cand_e - np.dot(cand_e, n_vec) * n_vec
if np.linalg.norm(u_vec) < 0.2:
    fallback = np.array([-1.0, 0.0, 0.0]) if abs(n_vec[0]) < 0.8 else np.array([0.0, -1.0, 0.0])
    u_vec = fallback - np.dot(fallback, n_vec) * n_vec
u_vec = u_vec / (np.linalg.norm(u_vec) + 1e-12)
v_vec = np.cross(n_vec, u_vec)
v_vec = v_vec / (np.linalg.norm(v_vec) + 1e-12)

# 将原模型包围盒 8 个角点投影到局部坐标系，得到真实安全边界
corners = np.array([
    [x, y, z]
    for x in (bbox["min_x"], bbox["max_x"])
    for y in (bbox["min_y"], bbox["max_y"])
    for z in (bbox["min_z"], bbox["max_z"])
], dtype=float)
rel_corners = corners - plane_pt
box_u = rel_corners @ u_vec
box_v = rel_corners @ v_vec
box_n = rel_corners @ n_vec

u_min_body, u_max_body = float(box_u.min()), float(box_u.max())
v_min_body, v_max_body = float(box_v.min()), float(box_v.max())
n_max_body = float(box_n.max())

# 3. 计算安装孔在局部坐标系 (u, v) 中的精确位置
hole_specs = []
for h in holes:
    hc = np.array(h["center"], dtype=float)
    rel = hc - plane_pt
    hu = float(np.dot(rel, u_vec))
    hv = float(np.dot(rel, v_vec))
    hd = float(h.get("diameter") or 4.0) + hole_clear
    hole_specs.append((hu, hv, hd))

if hole_specs:
    u_lo = min(u_min_body, min(h[0] - h[2] * 1.8 for h in hole_specs))
    u_hi = max(u_max_body, max(h[0] + h[2] * 1.8 for h in hole_specs))
    v_lo = min(v_min_body, min(h[1] - h[2] * 1.8 for h in hole_specs))
    v_hi = max(v_max_body, max(h[1] + h[2] * 1.8 for h in hole_specs))
else:
    u_lo, u_hi = u_min_body, u_max_body
    v_lo, v_hi = v_min_body, v_max_body

# 若原模型沿 +n 方向在安装面前方存在凸台/输出轴（如步进电机定位止口与轴），自动开中心避让通孔
pilot_dia = 0.0
if n_max_body > 0.2:
    if len(hole_specs) >= 3:
        hu_c = sum(h[0] for h in hole_specs) / len(hole_specs)
        hv_c = sum(h[1] for h in hole_specs) / len(hole_specs)
        min_hole_dist = min(math.hypot(h[0] - hu_c, h[1] - hv_c) - h[2] * 0.5 for h in hole_specs)
        # 在确保不与安装孔相交的前提下开出足够大的避让孔
        pilot_dia = max(0.0, min(min_hole_dist * 1.6, min(u_hi - u_lo, v_hi - v_lo) * 0.65))
        pilot_center = (hu_c, hv_c)
    else:
        pilot_dia = min(u_hi - u_lo, v_hi - v_lo) * 0.55
        pilot_center = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)
else:
    pilot_center = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)

# 建立贴合安装面外侧（带 clearance 安全间隙）的局部工作平面
mount_origin = plane_pt + n_vec * clearance
mount_plane = b3d.Plane(
    origin=b3d.Vector(*mount_origin.tolist()),
    x_dir=b3d.Vector(*u_vec.tolist()),
    z_dir=b3d.Vector(*n_vec.tolist()),
)

plate_v_center = (v_lo + v_hi) * 0.5
plate_v_size = max(v_hi - v_lo, 20.0)

if part_type == "adapter_plate":
    plate_u_center = (u_lo + u_hi) * 0.5
    plate_u_size = max(u_hi - u_lo, 20.0) + max(flange_ext, 0.0) * 0.25
    with b3d.BuildPart() as bp:
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations((plate_u_center, plate_v_center)):
                b3d.RectangleRounded(plate_u_size, plate_v_size, min(fillet_r, plate_v_size * 0.2))
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)
    result = bp.part

elif part_type == "flange_collar":
    outer_r = max(u_hi - u_lo, v_hi - v_lo) * 0.58
    center_uv = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)
    with b3d.BuildPart() as bp:
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations(center_uv):
                b3d.Circle(outer_r)
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)
    result = bp.part

else:
    # 标准工业 L 型安装支架（90° 折弯底板 + 腰型孔 + 两侧防干涉加强筋）
    # 安装立板在 u 方向延伸至 u_max_body + clearance + thickness，确保底板完全位于机身外部零干涉
    u_flange_inner = u_max_body + clearance
    u_flange_outer = u_flange_inner + thickness
    plate_u_min = u_lo
    plate_u_max = u_flange_outer
    plate_u_size = plate_u_max - plate_u_min
    plate_u_center = (plate_u_min + plate_u_max) * 0.5

    # 底板沿 -n 方向（机身外侧包覆方向）延伸，长度至少为 25mm
    base_len = max(flange_ext, 25.0)
    # 若有加强筋，预留外侧筋板厚度并加在主体两翼外沿（留 clearance 避开机身）
    with b3d.BuildPart() as bp:
        # 1) 安装立板（贴合安装面外侧，含精确过孔与中心避让孔）
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations((plate_u_center, plate_v_center)):
                b3d.Rectangle(plate_u_size, plate_v_size)
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)

        # 2) 90° 垂直延伸底板（位于 u ∈ [u_flange_inner, u_flange_outer]，沿 -n 延伸 base_len）
        base_plane_origin = mount_origin + u_vec * u_flange_inner
        base_plane = b3d.Plane(
            origin=b3d.Vector(*base_plane_origin.tolist()),
            x_dir=b3d.Vector(*(-n_vec).tolist()),
            z_dir=b3d.Vector(*u_vec.tolist()),
        )
        # 在 base_plane 中：局部 X 对应 -n（底板延伸方向，起点 -thickness 至 base_len - thickness），局部 Y 对应 -v
        # 校验右手系 y_dir = z_dir × x_dir = u × (-n) = v
        base_x_min = -thickness
        base_x_max = base_len - thickness
        base_x_center = (base_x_min + base_x_max) * 0.5
        base_y_center = plate_v_center

        with b3d.BuildSketch(base_plane):
            with b3d.Locations((base_x_center, base_y_center)):
                b3d.Rectangle(base_len, plate_v_size)
            # 在底板外伸区域打腰型安装孔（避开立板连接根部）
            if slot_count > 0 and base_len > thickness + slot_dia * 2.0:
                slot_x = (thickness * 0.5 + base_x_max) * 0.55
                usable_span = max(plate_v_size - slot_dia * 2.2, 4.0)
                eff_slot_len = max(slot_len, slot_dia)
                eff_slot_len = min(eff_slot_len, max(slot_dia, (base_x_max - 4.0) * 0.7))
                for idx in range(slot_count):
                    if slot_count == 1:
                        sy = base_y_center
                    else:
                        frac = idx / (slot_count - 1) - 0.5
                        sy = base_y_center + frac * usable_span
                    with b3d.Locations((slot_x, sy)):
                        if eff_slot_len > slot_dia + 0.5:
                            b3d.SlotOverall(eff_slot_len, slot_dia, mode=b3d.Mode.SUBTRACT)
                        else:
                            b3d.Circle(slot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)

        # 3) 两侧外沿三角形加强筋（紧贴机身 Y 两侧之外 + clearance，零干涉并显著增强 L 型抗弯刚度）
        if rib_t > 0.5:
            rib_u_leg = min(plate_u_size * 0.62, max(12.0, (u_flange_inner - u_lo) * 0.55))
            rib_n_leg = min(base_len * 0.58, max(15.0, base_len - thickness - 6.0))
            for side in (-1.0, 1.0):
                # 筋板置于机身 v_min/v_max 外侧留 clearance，并通过搭接厚度连回立板和底板
                if side > 0:
                    rib_v_start = v_max_body + clearance
                    rib_z_dir = v_vec
                    rib_x_dir = u_vec
                    # 右手系 y_dir = v × u = -n
                    pts = [
                        (u_flange_outer, -thickness),
                        (u_flange_outer, rib_n_leg),
                        (u_flange_inner - rib_u_leg, -thickness),
                    ]
                else:
                    rib_v_start = v_min_body - clearance
                    rib_z_dir = -v_vec
                    rib_x_dir = u_vec
                    # 右手系 y_dir = (-v) × u = +n
                    pts = [
                        (u_flange_outer, thickness),
                        (u_flange_outer, -rib_n_leg),
                        (u_flange_inner - rib_u_leg, thickness),
                    ]
                # 同步将立板/底板侧边桥接段与加强筋平滑融合（向内搭接 0.0mm，靠侧翼厚板与主体在 +n / +u 外表面连接）
                rib_origin = mount_origin + v_vec * rib_v_start
                rib_plane = b3d.Plane(
                    origin=b3d.Vector(*rib_origin.tolist()),
                    x_dir=b3d.Vector(*rib_x_dir.tolist()),
                    z_dir=b3d.Vector(*rib_z_dir.tolist()),
                )
                with b3d.BuildSketch(rib_plane):
                    b3d.Polygon(*pts, align=None)
                b3d.extrude(amount=rib_t)

                # 将立板和底板在侧边延伸覆盖 clearance + rib_t，确保加强筋与主体形成连续实体（同时绝对不进入机身内部）
                bridge_u_origin = mount_origin + v_vec * (v_max_body if side > 0 else v_min_body)
                bridge_plane = b3d.Plane(
                    origin=b3d.Vector(*bridge_u_origin.tolist()),
                    x_dir=b3d.Vector(*u_vec.tolist()),
                    z_dir=b3d.Vector(*(v_vec if side > 0 else -v_vec).tolist()),
                )
                with b3d.BuildSketch(bridge_plane):
                    if side > 0:
                        # 局部 Y 对应 -n：立板占据 y ∈ [-thickness, 0]，底板占据 x ∈ [u_flange_inner, u_flange_outer], y ∈ [-thickness, rib_n_leg]
                        with b3d.Locations(((plate_u_min + plate_u_max) * 0.5, -thickness * 0.5)):
                            b3d.Rectangle(plate_u_size, thickness)
                        with b3d.Locations(((u_flange_inner + u_flange_outer) * 0.5, (rib_n_leg - thickness) * 0.5)):
                            b3d.Rectangle(thickness, rib_n_leg + thickness)
                    else:
                        # 局部 Y 对应 +n：立板占据 y ∈ [0, thickness]，底板占据 x ∈ [u_flange_inner, u_flange_outer], y ∈ [-rib_n_leg, thickness]
                        with b3d.Locations(((plate_u_min + plate_u_max) * 0.5, thickness * 0.5)):
                            b3d.Rectangle(plate_u_size, thickness)
                        with b3d.Locations(((u_flange_inner + u_flange_outer) * 0.5, (thickness - rib_n_leg) * 0.5)):
                            b3d.Rectangle(thickness, rib_n_leg + thickness)
                b3d.extrude(amount=clearance + rib_t)

    result = bp.part
'''


class LlmOrchestrator:
    """负责工程参数解析、代码生成以及最多 3 次异常堆栈自愈重试。"""

    def __init__(
        self,
        settings: Settings,
        chat_completion_fn: Callable[[list[dict[str, str]]], Awaitable[str]] | None = None,
    ) -> None:
        self._settings = settings
        # 允许测试注入协议级 stub，但不影响正式 OpenAI-compatible HTTP 调用
        self._custom_chat_fn = chat_completion_fn

    @property
    def has_llm(self) -> bool:
        return self._custom_chat_fn is not None or self._settings.llm_configured

    async def _call_chat_completion(self, messages: list[dict[str, str]]) -> str:
        if self._custom_chat_fn is not None:
            return await self._custom_chat_fn(messages)

        if not self._settings.llm_configured:
            raise RuntimeError(
                "尚未配置 LLM_API_KEY。请在根目录 .env 中配置 OpenAI-compatible 模型凭据，"
                "或显式切换为确定性参数化模板模式。"
            )

        base_url = self._settings.llm_base_url.rstrip("/")
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._settings.llm_api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._settings.llm_model,
            "temperature": 0.15,
            "messages": messages,
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"])

    async def plan_engineering_params(
        self,
        prompt: str,
        model_bbox: dict[str, Any],
        selected_elements: list[GeometricElement],
        prefer_mode: str = "auto",
    ) -> PlanResponse:
        """阶段 3：将自然语言意图 + 精确几何坐标转为待人工确认的工程参数 JSON。"""
        warnings: list[str] = []
        if not selected_elements:
            warnings.append("尚未选中基准平面或安装孔，已默认参考原模型顶面与全局包围盒。")

        if prefer_mode == "llm" and not self.has_llm:
            raise RuntimeError(
                "已强制选择 LLM 模式，但当前未配置 LLM_API_KEY。请先在 .env 中配置密钥。"
            )

        use_llm = (prefer_mode == "llm") or (prefer_mode == "auto" and self.has_llm)
        if use_llm:
            user_msg = build_plan_user_message(
                prompt=prompt,
                model_bbox=model_bbox,
                selected_elements=[el.model_dump() for el in selected_elements],
            )
            raw = await self._call_chat_completion(
                [
                    {"role": "system", "content": PLAN_SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ]
            )
            parsed = _extract_json_block(raw)
            params_dict = parsed.get("params", parsed)
            params_dict["design_mode"] = "llm"
            params = EngineeringParams.model_validate(params_dict)
            reasoning = str(parsed.get("reasoning") or "已由大模型结合选定几何上下文提取工程参数。")
            return PlanResponse(
                mode_used="llm",
                params=params,
                reasoning=reasoning,
                selected_elements=selected_elements,
                warnings=warnings,
            )

        if prefer_mode == "auto" and not self.has_llm:
            warnings.append("未配置 LLM_API_KEY，当前使用本地确定性参数化模板解析（非大模型输出）。")

        params, reasoning = _parse_params_heuristically(prompt, selected_elements)
        return PlanResponse(
            mode_used="parametric_template",
            params=params,
            reasoning=reasoning,
            selected_elements=selected_elements,
            warnings=warnings,
        )

    async def generate_and_execute_with_retry(
        self,
        prompt: str,
        original_step_path: Path,
        model_bbox: dict[str, Any],
        selected_elements: list[GeometricElement],
        params: EngineeringParams,
        output_dir: Path,
        custom_code: str | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[str, str, SandboxResult, list[AttemptLog]]:
        """阶段 4：代码生成 + 沙箱执行 + 最多 N 次异常堆栈自动自愈重试。

        返回: (mode_used, final_code, sandbox_result, attempts)
        """
        selected_dicts = [el.model_dump() for el in selected_elements]
        params_dict = params.model_dump()
        attempts: list[AttemptLog] = []

        async def _emit(payload: dict[str, Any]) -> None:
            if progress_cb is not None:
                await progress_cb(payload)

        # 分支 A：用户手动编辑了自定义脚本
        if custom_code and custom_code.strip():
            await _emit({"type": "status", "stage": "sandbox", "message": "正在沙箱中编译自定义 build123d 脚本..."})
            res = execute_build123d_in_sandbox(
                code=custom_code,
                original_step_path=original_step_path,
                model_bbox=model_bbox,
                selected_elements=selected_dicts,
                params=params_dict,
                output_dir=output_dir,
                timeout_seconds=self._settings.sandbox_timeout_seconds,
            )
            attempts.append(AttemptLog(attempt=1, success=res.success, error=res.error, duration_ms=res.duration_ms))
            return "custom_code", custom_code, res, attempts

        # 分支 B：确定性参数化模板模式
        if params.design_mode == "parametric_template":
            await _emit({"type": "status", "stage": "template", "message": "正在使用确定性参数化模板生成 build123d 代码..."})
            code = generate_parametric_template_code()
            await _emit({"type": "status", "stage": "sandbox", "message": "正在隔离沙箱中执行 OCCT 几何建模..."})
            res = execute_build123d_in_sandbox(
                code=code,
                original_step_path=original_step_path,
                model_bbox=model_bbox,
                selected_elements=selected_dicts,
                params=params_dict,
                output_dir=output_dir,
                timeout_seconds=self._settings.sandbox_timeout_seconds,
            )
            attempts.append(AttemptLog(attempt=1, success=res.success, error=res.error, duration_ms=res.duration_ms))
            return "parametric_template", code, res, attempts

        # 分支 C：真实 LLM 代码生成 + 最多 max_retries 次编译自愈闭环
        max_retries = max(1, int(self._settings.llm_max_retries))
        messages: list[dict[str, str]] = [
            {"role": "system", "content": CODEGEN_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_codegen_user_message(
                    prompt=prompt,
                    model_bbox=model_bbox,
                    selected_elements=selected_dicts,
                    params=params_dict,
                ),
            },
        ]

        last_code = ""
        last_result = SandboxResult(success=False, duration_ms=0, error="未执行任何建模尝试")

        for attempt in range(1, max_retries + 1):
            await _emit(
                {
                    "type": "attempt",
                    "stage": "llm_codegen",
                    "attempt": attempt,
                    "max_attempts": max_retries,
                    "message": f"第 {attempt}/{max_retries} 次请求大模型生成 build123d 建模代码...",
                }
            )
            raw_reply = await self._call_chat_completion(messages)
            code = _extract_python_block(raw_reply)
            last_code = code

            await _emit(
                {
                    "type": "attempt",
                    "stage": "sandbox",
                    "attempt": attempt,
                    "max_attempts": max_retries,
                    "message": f"第 {attempt}/{max_retries} 次沙箱编译执行中...",
                }
            )
            res = execute_build123d_in_sandbox(
                code=code,
                original_step_path=original_step_path,
                model_bbox=model_bbox,
                selected_elements=selected_dicts,
                params=params_dict,
                output_dir=output_dir,
                timeout_seconds=self._settings.sandbox_timeout_seconds,
            )
            last_result = res
            attempts.append(
                AttemptLog(
                    attempt=attempt,
                    success=res.success,
                    error=res.error,
                    duration_ms=res.duration_ms,
                )
            )
            if res.success:
                await _emit(
                    {
                        "type": "status",
                        "stage": "sandbox",
                        "message": f"第 {attempt} 次编译通过（耗时 {res.duration_ms} ms）。",
                    }
                )
                return "llm", code, res, attempts

            # 失败时将异常堆栈追加进多轮上下文，供下一次自愈重写
            messages.append({"role": "assistant", "content": f"```python\n{code}\n```"})
            messages.append(
                {
                    "role": "user",
                    "content": build_retry_user_message(code, res.error or "未知错误", attempt),
                }
            )
            await _emit(
                {
                    "type": "attempt",
                    "stage": "self_heal",
                    "attempt": attempt,
                    "max_attempts": max_retries,
                    "message": f"第 {attempt} 次执行报错，已将堆栈反馈给大模型准备重试。",
                }
            )

        return "llm", last_code, last_result, attempts
