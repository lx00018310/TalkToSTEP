# TalkToSTEP

基于已有工业中间格式模型（STEP / IGES），通过 **3D 视觉点选锚定 + 自然语言/语音描述**，自动生成配套结构件并输出 3D 模型与 2D 工程零件图（DXF / SVG / PDF）的本地开源工具。

## 核心能力

- **原模型只读解析**：使用 `build123d`（OpenCASCADE 内核）导入 `.step` / `.stp` / `.iges` / `.igs`，提取全部平面与圆柱孔的毫米级精确几何上下文，并逐面命名导出 GLB，保证前后端拓扑 ID 一致。
- **Z-up 统一坐标系 3D 交互**：React + Three.js 视口展示装配体，支持鼠标点选平面/孔位高亮、原模型半透明/隐藏对比及 Z 轴剖切。
- **参数确认与沙箱自愈建模**：先输出结构化工程参数 JSON 供确认微调，再通过 AST 校验 + 独立子进程沙箱执行 `build123d` 代码；支持最多 3 次异常堆栈自动重试与 OCCT 真实布尔干涉检查。
- **一键导出 3D 与 2D 零件图**：导出独立零件 `.step`、装配体 `.step`，并基于 `build123d` HLR 投影与 `ezdxf` 自动生成标准图框、分图层、1:1 比例三视图+等轴测图（`.dxf` / `.svg` / `.pdf` 及打包 `.zip`）。
- **标准 stdio MCP Server**：暴露 `inspect_step`、`build_part`、`check_interference`、`generate_drawing` 四个工具，供外部 AI Agent 直接调用。

## 文档索引

- 文档总索引：[docs/00_INDEX.md](docs/00_INDEX.md)
- 本地开发实施计划：[docs/261229_TalkToSTEP_Local_Dev_Plan.md](docs/261229_TalkToSTEP_Local_Dev_Plan.md)
- 系统架构与接口契约：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- AI 协作与开发规范：[AGENTS.md](AGENTS.md)

## 环境要求

- Python `3.11`（推荐通过 `uv` 创建独立虚拟环境，规避 OCP 依赖冲突）
- Node.js `20+` 与 `npm`

## 快速开始（Windows PowerShell）

### 1. 初始化后端环境

```powershell
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
Copy-Item .env.example .env
```

按需在 `.env` 中填入 OpenAI-compatible 的 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`。
未配置密钥时，仍可使用内置 42 步进电机样例与“确定性参数化模板”模式体验完整建模、干涉检查与 2D 出图链路。

### 2. 日常单进程启动（推荐：构建前端后仅需启动后端）

```powershell
Set-Location frontend
npm install
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

浏览器直接访问 `http://127.0.0.1:8000`（后端启动时会自动预热常驻隔离沙箱 Worker，并在检测到 `frontend/dist` 时托管前端页面）。

### 3. 前后端分离热重载开发模式

```powershell
# 终端 1：启动后端（8000 端口）
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# 终端 2：启动前端 Vite 热重载（5173 端口，自动代理 /api、/files、/ws）
Set-Location frontend
npm run dev
```

浏览器访问 `http://localhost:5173`。

### 4. 运行 stdio MCP Server

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.mcp_server.server
```

### 5. 运行自动化测试

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest -v
```

## 已知限制

- 自动 2D 出图聚焦于 1:1 精确轮廓线、虚线隐藏线、标准图框及外形总尺寸/关键圆孔标注；复杂形位公差（GD&T）与防重叠精细排版需在 AutoCAD / CAXA 中进一步完善。
- 后端离线语音转写依赖可选包 `faster-whisper`（`pip install -e ".[asr]"`）；浏览器端默认使用 Web Speech API（按住空格键即可语音输入）。

## 许可证

MIT — 详见 [LICENSE](LICENSE)。
