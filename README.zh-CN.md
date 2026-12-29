<div align="center">

<img src="docs/assets/logo.svg" width="96" height="96" alt="TalkToSTEP logo" />

<h1>TalkToSTEP</h1>

<h3>真实 STEP 模型 · 精确 B-Rep 几何 · 任意 AI Agent 直接调用</h3>

<p>
  <strong>把工业 STEP/IGES 三维模型、草图与口述需求直接交给 Claude Code、Codex、Gemini 或任意 MCP Agent。</strong><br/>
  TalkToSTEP 基于 <code>build123d</code>（OpenCASCADE 内核）提取毫米级平面与孔位，在 AST 隔离沙箱中迭代生成配套零件与装配体，<br/>
  执行真实布尔干涉核验，双输出离线预览（四视图标注 PNG/SVG + 单文件 3D 交互 HTML），并导出 1:1 2D 工程图（DXF/SVG/PDF）。
</p>

<p>
  <img src="docs/assets/badges.svg" alt="TalkToSTEP v0.2.0 · Python 3.11+ · 34 MCP Tools · build123d / OCCT · CLI + stdio MCP · MIT" />
</p>

<p>
  <a href="#快速开始windows-powershell">快速开始</a> ·
  <a href="#四步核心工作流">四步闭环</a> ·
  <a href="docs/TOOLS.md">34 个工具</a> ·
  <a href="docs/ARCHITECTURE.md">系统架构</a> ·
  <a href="skills/talktostep/SKILL.md">Agent 技能</a> ·
  <a href="README.md">English</a> ·
  <strong>简体中文</strong>
</p>

</div>

---

## 什么是 TalkToSTEP？

**TalkToSTEP** 是一个开源、本地优先、**原生面向 AI Agent 的工业三维建模与 2D 工程图纯工具集**（基于 `build123d`/OpenCASCADE、`trimesh`、`ezdxf`、`reportlab`）。

它**不内置大模型 API、不依赖常驻 Web 服务**，也不绑死在重型前后端软件外壳里。你只需通过 **CLI** 或 **stdio MCP** 将 TalkToSTEP 接入任意 AI Agent，即可围绕已有 `.step`/`.stp`/`.iges`/`.igs` 中间格式三维模型，完成从几何解析、口述/画图/3D 点选需求对齐、沙箱迭代建模、真实布尔干涉审查，到 1:1 2D 工程图（DXF/SVG/PDF/PNG）与 ZIP 交付包生成的全流程。

## 核心优势

- **纯工具集形态（零内置 LLM API / 零常驻 Web 服务）**：34 个带 JSON Schema 校验的原子工具按 7 大领域组织，支持 `tool list / find / describe / call` 与零 SDK 漂移的标准 JSON-RPC 2.0 `stdio MCP`。
- **双输出离线预览（Agent 看图自检 + 人工 3D 点选）**：每次导入或建模自动产出 ① **静态四视图标注图（SVG + PNG）**，供多模态 AI Agent 直接看图核验几何；② **单文件零网络离线 3D 交互 HTML（`*_3d_viewer.html`）**，浏览器双击即开，支持 CAD Z-up 旋转缩放、Z 轴剖切、原模型透明度切换、直接点击选中 `plane_xxx`/`hole_xxx` 并一键复制元素 ID 回传给 Agent。
- **公私仓库严格隔离 + 本地工程 Git 管理**：公开主仓库仅存放通用工具集、技能、文档与测试；所有私有模型、部件、工程图均存于 `workspaces/<project_id>/`（严格 `.gitignore` 忽略），并通过 `project_init / project_commit / project_history / project_diff / project_tag / project_restore` 在每个私有工程内维护独立本地 Git + Git LFS 仓库。
- **毫米级 CAD Z-up 精确几何与独立核验门禁**：原模型只读解析、AST 白名单 + 独立子进程沙箱执行 `build123d` 代码、OCCT 真实布尔干涉检查（G01–G03）与 `ezdxf` / `reportlab` 1:1 工程图输出。

## 四步核心工作流

```text
STEP / IGES 中间格式三维模型
        │
        ▼  第一步：导入与解析 (create_project → import_model / load_sample_model)
  只读归档 + 毫米 Z-up 平面/孔位拓扑 + 双输出预览（四视图标注 PNG/SVG + 离线 3D 交互 HTML）
        │
        ▼  第二步：多模态交互与需求对齐 (inspect_elements / measure_geometry → upsert_requirement → propose_design → confirm_design)
  结合口述、草图、截图标注与 3D 点选 ID 冻结工程约束与尺寸，不盲猜
        │
        ▼  第三步：生成模型/部件/零件并反复修改 (build_part / build_parametric_part → verify_part → restore_revision / export_assembly)
  AST 沙箱自愈建模 + OCCT 真实干涉检查 + 新版双输出预览，多轮交互微调
        │
        ▼  第四步：生成工程图与本地 Git 归档 (generate_drawing → export_delivery_bundle → project_commit / project_tag)
  1:1 DXF / SVG / PDF / PNG 工程图 + ZIP 交付包 + 私有工程本地 Git 快照
```

## 快速开始（Windows PowerShell）

### 1. 安装依赖（Python 3.11）

```powershell
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
```

### 2. 环境自检与探索 34 个工具

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli doctor
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool list
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool find "工程图"
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool describe build_part
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool call list_projects --args "{}"
```

### 3. 接入 stdio MCP（Claude Code / Codex / Cursor / Gemini）

```json
{
  "mcpServers": {
    "talktostep": {
      "command": "<repo-root>/.venv/Scripts/python.exe",
      "args": ["-B", "-X", "utf8", "-m", "talktostep.cli", "mcp"]
    }
  }
}
```

## 34 个统一工具清单（7 大领域）

完整参数契约见 [`docs/TOOLS.md`](docs/TOOLS.md)。

| # | 领域 | 工具 | 用途 |
|---:|---|---|---|
| **1** | **环境与发现 (3)** | `check_environment`, `find_tools`, `describe_tool` | 检测依赖就绪状态、检索工具、查看输入 Schema |
| **2** | **工作区与本地 Git (10)** | `list_projects`, `create_project`, `get_context`, `project_init`, `project_status`, `project_commit`, `project_history`, `project_diff`, `project_tag`, `project_restore` | 管理 `workspaces/` 下隔离私有工程与独立本地 Git/LFS 版本历史 |
| **3** | **第一步：模型导入与几何核验 (5)** | `import_model`, `load_sample_model`, `inspect_elements`, `measure_geometry`, `query_region` | 只读导入 STEP/IGES、提取平面与孔位、生成双输出预览、精确测量间距与孔距 |
| **4** | **第二步：交互对齐与设计账本 (6)** | `upsert_requirement`, `list_requirements`, `add_question`, `resolve_question`, `propose_design`, `confirm_design` | 沉淀口述/草图/点选需求、登记工程歧义问题、冻结确认设计方案 |
| **5** | **第三步：建模、预览与迭代 (6)** | `build_part`, `build_parametric_part`, `list_revisions`, `restore_revision`, `export_assembly`, `render_preview` | AST 沙箱执行 `build123d` 代码或参数化模板、版本回滚、多部件装配与双输出预览 |
| **6** | **独立几何审查 (2)** | `check_interference`, `verify_part` | 真实 OCCT 布尔干涉检查与 G01–G03 几何质量门禁 |
| **7** | **第四步：工程图与交付 (2)** | `generate_drawing`, `export_delivery_bundle` | 生成 1:1 DXF/SVG/PDF/PNG 三视图工程图并打包最终 ZIP 交付物 |

## 常见问题（FAQ）

**TalkToSTEP 和传统桌面 CAD 软件（SolidWorks / FreeCAD / Fusion）有什么区别？**
传统 CAD 需要人工在图形界面逐笔草图与特征操作；TalkToSTEP 是专为 AI Agent 设计的本地无头工具集，让 AI 直接读取真实 STEP/IGES 几何证据，编写并验证参数化 `build123d`（OpenCASCADE）模型，产出离线 3D 交互预览与 1:1 工程图。

**TalkToSTEP 需要配置大模型 API Key 或常驻 Web 后端吗？**
不需要。TalkToSTEP 零内置 LLM API、零常驻 Web 服务，通过 CLI 或 `stdio MCP` 由你正在使用的 AI Agent 直接调用。

**私有客户模型与工程图会不会被误提交到公开仓库？**
不会。所有真实工程默认位于主仓库 `.gitignore` 严格忽略的 `workspaces/<project_id>/` 目录下，且每个私有工程内部支持独立本地 Git + Git LFS 版本追踪，公私彻底隔离。

## 许可证

MIT — 详见 [LICENSE](LICENSE)。
