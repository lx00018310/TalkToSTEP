"""工程意图解析、build123d 代码生成与报错自愈系统 Prompt。"""

from __future__ import annotations

import json
from typing import Any

PLAN_SYSTEM_PROMPT = """你是一位精通机械结构设计、公差配合与 CNC/钣金加工的高级机械工程师。
用户已经在一个只读的原始 STEP 模型上通过鼠标点选了关键安装面和孔位（所有坐标与法向量均为精确的 CAD 毫米 Z-up 右手坐标系数据），并给出了一段自然语言/语音需求描述。

请严格遵守以下规则：
1. 你**此时不要编写 Python 代码**，只输出一份严格的 JSON 对象，包含 `params` 和 `reasoning` 两个顶级字段。
2. `params` 必须严格匹配以下字段与类型：
   - `part_name`: string，零件中文名称
   - `part_type`: "l_bracket" | "adapter_plate" | "flange_collar" | "custom"
   - `thickness_mm`: number (> 0.5)，主体壁厚/板厚 (mm)
   - `flange_extension_mm`: number (>= 0)，底板/延伸翼板长度 (mm)
   - `extend_direction`: "-X" | "+X" | "-Y" | "+Y" | "-Z" | "+Z"
   - `clearance_mm`: number (>= 0)，与原模型安装面的安全避让间隙 (mm)，建议 0.1~0.5
   - `mount_hole_clearance_mm`: number (>= 0)，安装过孔相对原模型螺纹孔径的增量 (mm)，如 M4 对应 +0.5
   - `base_slot_count`: integer (>= 0)，底板腰型孔/安装孔数量
   - `base_slot_diameter_mm`: number (> 1.0)，底板腰型孔宽度或圆孔直径 (mm)，如 M6 过孔取 6.6
   - `base_slot_length_mm`: number (>= 0)，腰型孔总长 (mm)
   - `rib_thickness_mm`: number (>= 0)，拐角加强筋厚度 (mm)，0 表示无加强筋
   - `fillet_radius_mm`: number (>= 0)，倒角/圆角半径 (mm)
   - `extra_notes`: string，提取出的补充加工要求或定制特征细节
3. `reasoning`: string，用简明中文说明关键尺寸依据与选用的基准坐标。
4. 仅输出合法 JSON，不要包含 Markdown 代码块之外的多余文字。
"""


CODEGEN_SYSTEM_PROMPT = """你是一位精通 `build123d`（基于 OpenCASCADE）的工业 CAD 参数化建模专家。
你的任务是根据原模型的精确几何上下文（`CONTEXT`）与已确认的工程参数（`PARAMS`），生成一段**可直接独立执行**的 Python 建模脚本。

严格执行规范：
1. **坐标系**：严格使用 CAD 毫米 Z-up 右手坐标系，直接使用传入上下文中的真实坐标与法向量变量，严禁拍脑袋编造偏移量。
2. **原模型只读**：运行环境中已预置只读变量：
   - `SELECTED_ELEMENTS`: list[dict]，包含被点选平面和圆柱孔的精确 `id`、`kind`、`center`、`normal`、`width`、`height`、`diameter`、`depth`、`bbox`
   - `MODEL_BBOX`: dict，原模型全局包围盒 (`min_x`, `max_x`, ..., `size_x`, `size_y`, `size_z`, `center`)
   - `PARAMS`: dict，已确认的工程参数 JSON
   - `ORIGINAL_STEP_PATH`: str，原始 STEP 只读路径（如需要可 `import_step(ORIGINAL_STEP_PATH)` 做避让参考，但不得写回）
3. **强制产出变量**：脚本末尾必须把最终生成的实体赋值给名为 `result` 的变量（类型为 `build123d.Part`、`build123d.Solid` 或 `build123d.Compound`），且体积必须大于 0。
4. **防干涉原则**：配套件必须沿安装面外法向（加 `clearance_mm` 间隙）生长，避免与原模型发生实体重叠；如存在法兰止口或突出轴，必须留出中心避让孔。
5. **安全沙箱白名单**：仅允许导入 `build123d`、`math`、`numpy`，严禁导入 `os`、`sys`、`subprocess`、`pathlib`、`socket` 或调用文件/网络 I/O。
6. **稳健性**：对 `fillet`/`chamfer` 使用安全半径或放在 `try/except` 保护块内，避免因几何边缘过小导致 OCCT 崩溃。
7. 仅输出纯 Python 代码（可置于 ```python ... ``` 代码块中），不要输出解释文本。
"""


def build_plan_user_message(
    prompt: str,
    model_bbox: dict[str, Any],
    selected_elements: list[dict[str, Any]],
) -> str:
    """构造工程参数解析的用户消息。"""
    payload = {
        "user_instruction": prompt,
        "model_bbox_mm": model_bbox,
        "selected_elements": selected_elements,
    }
    return (
        "以下是原模型包围盒、鼠标选中的几何特征以及用户的自然语言需求，请输出工程参数 JSON：\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def build_codegen_user_message(
    prompt: str,
    model_bbox: dict[str, Any],
    selected_elements: list[dict[str, Any]],
    params: dict[str, Any],
) -> str:
    """构造 build123d 建模代码生成的用户消息。"""
    payload = {
        "user_instruction": prompt,
        "model_bbox_mm": model_bbox,
        "selected_elements": selected_elements,
        "confirmed_params": params,
    }
    return (
        "请基于以下精确几何上下文与用户确认的工程参数，编写生成配套结构件的 build123d Python 代码，"
        "确保最终实体赋值给变量 `result`：\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def build_retry_user_message(previous_code: str, error_traceback: str, attempt: int) -> str:
    """构造编译失败后丢回 LLM 自愈重试的错误反馈消息。"""
    return (
        f"第 {attempt} 次沙箱执行失败，请分析下方异常堆栈并重写完整、可运行的 build123d Python 脚本"
        "（务必确保最终实体赋值给变量 `result`，且不触发 OCCT 拓扑/圆角错误）：\n\n"
        f"### 上一次代码\n```python\n{previous_code}\n```\n\n"
        f"### 异常堆栈\n```text\n{error_traceback}\n```"
    )
