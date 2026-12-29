# TalkToSTEP 系统架构与接口契约

## 一、模块划分与边界

| 模块 | 路径 | 职责 | 禁止行为 |
| --- | --- | --- | --- |
| 几何解析与样例 | `backend/core/step_inspector.py`, `sample_parts.py` | 只读导入 STEP/IGES，提取平面/圆柱孔精确坐标，逐面导出带 ID 的 GLB | 修改原始导入文件、隐式旋转扭曲毫米坐标 |
| 沙箱执行器 | `backend/core/sandbox.py` | AST 安全检查 + 独立子进程限时运行 `build123d` 脚本并导出零件 STEP/GLB | 在 FastAPI 主进程直接 `exec` 不可信代码 |
| 干涉检查 | `backend/core/interference.py` | OCCT 布尔交集检查新旧实体碰撞体积与碰撞边界盒 | 用包围盒近似替代真实布尔交集 |
| 2D 出图引擎 | `backend/core/drawing_gen.py` | `build123d` HLR 四视图投影、1:1 DXF 导出、SVG 预览与 PDF 生成 | 歪曲 1:1 物理尺寸比例 |
| 历史版本 | `backend/core/history.py` | 持久化每次生成参数、Python 脚本、模型路径与干涉报告，支持一键回退 | 覆盖历史版本产物 |
| AI 与语音服务 | `backend/services/llm_service.py`, `asr_service.py` | OpenAI-compatible 参数提取/代码生成/最多 3 次自愈重试；确定性模板生成；可选 Faster-Whisper 转写 | 未配置模型时伪造 LLM 成功响应 |
| MCP Server | `backend/mcp_server/server.py` | 通过 stdio 暴露 `inspect_step`、`build_part`、`check_interference`、`generate_drawing` | 绕过沙箱直接执行代码 |
| Web API | `backend/main.py` | REST 文件管理、建模编排、导出下载与 WebSocket 实时状态推送 | 将临时产物写入工作区外部 |
| 3D 前端工作台 | `frontend/src/` | Z-up 视口渲染、面/孔高亮拾取、语音/文字输入、参数微调、历史回退、2D 图纸预览 | 前端修改 CAD 几何真理数据 |

## 二、坐标系与拓扑 ID 映射约定

1. **统一坐标系**：全栈采用 CAD 标准 **毫米（mm）+ Z 轴朝上（Z-up）右手坐标系**。
2. **零错位叠加**：后端解析原始 STEP 与导出新零件 GLB 均保持原始毫米顶点坐标不变；前端 Three.js 视口设置相机 `up = (0, 0, 1)` 且基准网格位于 XY 平面，原模型与新零件可直接同坐标系叠加，无需任何 90° 转换。
3. **拓扑 ID 映射**：后端基于 OCCT 对实体执行一次 `BRepMesh_IncrementalMesh` 后，逐 `Face` 提取三角形并作为 `trimesh.Scene` 中的独立命名网格节点（如 `plane_001`、`hole_001`、`other_001`）写入 GLB。前端点击命中子 Mesh 后，读取 `mesh.name` 即可无歧义定位到后端结构化几何上下文。

## 三、端到端数据流

```text
STEP / IGES 文件（或内置 42 步进电机样例）
   │
   ▼  POST /api/sessions/upload 或 /api/sessions/sample
原模型只读保存 + 逐面 GLB + 几何元素清单 (planes / holes / bbox)
   │
   ▼  前端 3D 视口点选基准面与安装孔
选中元素 IDs + 语音/文字自然语言描述
   │
   ▼  POST /api/sessions/{sid}/plan
工程参数 JSON（LLM 解析或参数化模板）→ 前端右侧 ParamForm 人工确认/微调
   │
   ▼  POST /api/sessions/{sid}/generate (+ WebSocket 实时进度)
代码生成 → AST 校验 → 独立子进程沙箱执行（异常最多重试 3 次）→ OCCT 布尔干涉检查
   │
   ▼  生成版本记录 v1/v2/...（GLB + STEP + build123d 脚本 + 干涉报告）
前端原模型+新零件叠加预览 / 透明对比 / 剖切 / 历史回退
   │
   ▼  POST /api/sessions/{sid}/versions/{vid}/drawing
独立零件 STEP + 装配体 STEP + 1:1 DXF + 预览 SVG + 打印 PDF + 一键打包 ZIP
```

## 四、MCP 工具契约

| 工具名 | 核心参数 | 返回内容 |
| --- | --- | --- |
| `inspect_step` | `step_path`, `export_glb_path?` | 实体包围盒、全部平面/圆柱孔列表与可选逐面 GLB 路径 |
| `build_part` | `step_path`, `code`, `selected_elements?`, `output_dir` | 沙箱执行结果、生成零件 STEP/GLB 路径、包围盒与报错堆栈 |
| `check_interference` | `original_step_path`, `part_step_path` | 是否干涉、干涉体积（mm³）、干涉区域包围盒 |
| `generate_drawing` | `part_step_path`, `output_dir`, `title?`, `paper_size?` | DXF / SVG / PDF 文件路径与视图/尺寸摘要 |

## 五、技术选型评估与局部演进触发点

| 模块 | 当前技术栈 | 启动期定位 | 迭代期局部重构触发条件与方向 |
| --- | --- | --- | --- |
| 3D 几何内核 | Python 3.11 + `build123d` (OCP) | 贴合 B-Rep/STEP 与 LLM Python 代码生成，阻力最小 | 无需更换语言；大装配体高频计算时可局部下沉热路径至 C++/OCP 原生调用 |
| 沙箱执行 | AST 白名单 + 独立子进程 | 本地单机安全且实现最简 | 每次冷启动 `import build123d` 耗时约 6–8 秒；高频交互时局部演进为常驻预热 Worker 进程池，多人托管时升级为容器/微虚机隔离 |
| 2D 工程图 | `build123d` HLR + `ezdxf` + 自绘 SVG + `reportlab` | 零外部系统依赖，保证 1:1 DXF 准确 | 若引入剖视图、形位公差与自动防重叠标注，局部重构为以 DXF 为单一事实源并统一渲染 SVG/PDF |
| 3D 前端视口 | React + Vite + Three.js (`R3F`/`drei`) | 快速搭建 3D 交互、Web Speech 与表单工作台 | 若需边/顶点精准捕捉、万级面实例化渲染或缩减 ~988 kB 前端包体积，仅将 `Viewport3D.tsx` 局部替换为原生 Three.js 封装；日常本地使用可将 `frontend/dist` 挂载至 FastAPI 实现单进程运行 |
