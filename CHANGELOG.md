# CHANGELOG

所有重要变更按日期倒序记录于本文件顶部。

## 2026-12-29 (v0.2.0 — 纯 AI Agent 工具集架构重构)

- **彻底剥离传统软件外壳与内置 LLM API**：参照 `cad2sim` 架构，清理原有 `frontend/`（React 前端）、`backend/main.py`（FastAPI 常驻服务）、`llm_service.py`（内置大模型 API 调用）与 `asr_service.py`，重构为干净的 `talktostep` 纯工具集仓库（CLI + stdio MCP + `skills/talktostep/SKILL.md`）。
- **统一 34 工具目录（7 大领域）**：新增 `talktostep/runtime/tools.py`、`talktostep/runtime/mcp_server.py` 与 `talktostep/cli.py`，提供 `doctor`、`tool list/find/describe/call` 与 `mcp` 入口，全面覆盖四步闭环：
  1. 导入中间格式三维模型（`import_model`、`load_sample_model`、`inspect_elements`、`measure_geometry`、`query_region`）；
  2. 口述/画图/点选交互与需求对齐（`upsert_requirement`、`list_requirements`、`add_question`、`resolve_question`、`propose_design`、`confirm_design`）；
  3. 沙箱建模、部件/装配体生成与反复迭代修改（`build_part`、`build_parametric_part`、`list_revisions`、`restore_revision`、`export_assembly`、`render_preview`、`check_interference`、`verify_part`）；
  4. 自动 1:1 2D 工程图与打包交付（`generate_drawing`、`export_delivery_bundle`）。
- **新增双输出离线预览引擎（`talktostep/core/preview_gen.py`）**：
  - 静态四视图标注预览图（SVG + Pillow PNG），供 AI Agent 与用户直接看图自检几何；
  - 单文件零网络离线 3D 交互 HTML（浏览器双击即开，支持 CAD Z-up 旋转缩放、Z 轴剖切、原模型透明度切换、直接点击拾取 `plane_xxx`/`hole_xxx` 并一键复制元素 ID 回传给 Agent）。
- **公私数据严格隔离 + 本地工程 Git 管理**：新增 `workspaces/`（受 `.gitignore` 严格忽略，仅追踪 `.gitkeep`）与 `talktostep/core/project_git.py`，为每个私有工程提供独立的 `project_init / project_status / project_commit / project_history / project_diff / project_tag / project_restore`（支持 Git LFS 与 `talktostep.lock.json`）。

## 2026-12-29 (v0.1.0 — 初始全栈 MVP)

- 完成两项高优先级局部性能优化与单进程运行改造：常驻沙箱 Worker 预热与 FastAPI 单进程托管。
- 完成 TalkToSTEP 初始 MVP：基于 `build123d` 的 STEP/IGES 只读解析、AST 白名单子进程沙箱、OCCT 布尔干涉检查、自动 2D 工程出图（DXF/SVG/PDF）与基础 MCP Server。
- 初始化 TalkToSTEP Git 仓库与工程规范文件。
