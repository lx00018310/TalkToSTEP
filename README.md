# TalkToSTEP

**面向 AI Agent 的本地 STEP/IGES 工业三维建模、双输出预览与 2D 工程图纯工具集（CLI + stdio MCP）。**

TalkToSTEP 不内置大模型 API、不依赖常驻 Web 服务，也不强绑定重型前端软件——你只需把 TalkToSTEP 通过 **CLI** 或 **stdio MCP** 接入任意 AI Agent（Claude Code、Codex、Gemini、Cursor 等），即可由 AI Agent 编排完成从中间格式 3D 模型导入、口述/画图/点选交互对齐、沙箱建模与反复迭代，到 1:1 2D 工程图交付的完整闭环。

## 核心特点

- **纯工具集形态（零内置 LLM API / 零常驻 Web 服务）**：34 个带 JSON Schema 校验的原子工具按 7 个领域组织，支持 `tool list / find / describe / call` 与标准 `stdio MCP`。
- **双输出离线预览（Agent 看图 + 人工交互）**：每次导入或建模自动产出 ① **静态四视图标注图（SVG + PNG）**，供 AI Agent 直接看图核验几何；② **单文件离线 3D 交互 HTML**（零网络、零后端、浏览器双击即开），支持 CAD Z-up 旋转缩放、Z 轴剖切、原模型透明对比、点击选中平面/孔位并一键复制元素 ID 回传给 Agent。
- **公私仓库严格分离 + 本地工程 Git 管理**：主仓库仅存放公开通用工具集；所有私有模型、部件、工程图均存于 `workspaces/<project_id>/`（严格 `.gitignore` 隔离），并通过内置 `project_init / project_commit / project_history / project_diff / project_tag / project_restore` 在每个私有工程内维护独立本地 Git + Git LFS 仓库。
- **CAD Z-up 毫米精确几何与独立核验门禁**：基于 `build123d`（OpenCASCADE 内核）实现原模型只读解析、AST 白名单 + 独立子进程沙箱建模、真实 OCCT 布尔干涉检查与 `ezdxf` / `reportlab` 1:1 工程图生成。

## 四步核心工作流

```text
STEP / IGES 中间格式三维模型
        │
        ▼  第一步：导入与解析 (create_project → import_model / load_sample_model)
  只读归档 + 毫米 Z-up 平面/孔位拓扑 + 双输出预览（多视角图 + 离线 3D 交互 HTML）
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

### 2. 检查环境并探索 34 个工具

```powershell
# 检查 Python、build123d/OCCT、ezdxf、trimesh、reportlab、Pillow、Git 与 Git LFS
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli doctor

# 按 7 大领域列出全部工具
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool list

# 按中英文关键词检索工具
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool find "工程图"

# 查看任意工具的完整 JSON Schema 契约
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool describe build_part

# 直接调用工具（默认工作区指向 ./workspaces）
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool call list_projects --args "{}"
```

### 3. 接入 stdio MCP（Claude Code / Codex / Cursor / Gemini）

将 `<repo-root>` 替换为本仓库本地路径（默认管理 `<repo-root>/workspaces`，可通过 `--dir` 或 `TALKTOSTEP_WORKSPACE_DIR` 覆盖）：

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

## 文档索引

- Agent 操作技能：[`skills/talktostep/SKILL.md`](skills/talktostep/SKILL.md)
- 工具契约说明：[`docs/TOOLS.md`](docs/TOOLS.md)
- 系统架构与红线：[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- AI 协作与开发规范：[`AGENTS.md`](AGENTS.md)
- 变更日志：[`CHANGELOG.md`](CHANGELOG.md)

## 许可证

MIT — 详见 [LICENSE](LICENSE)。
