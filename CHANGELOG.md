# CHANGELOG

所有重要变更按日期倒序记录于本文件顶部。

## 2026-12-29 (v0.2.0 — SEO/GEO 优化与双语文档体系)

- 参照 `cad2sim` 落地完整开源项目 SEO / GEO 优化：
  - 将 `README.md` 升级为英文默认落地页（含 FAQ、Playbooks、34 工具总表与语言切换），新增简体中文版 `README.zh-CN.md`。
  - 新增零外部请求的矢量品牌资产 `docs/assets/logo.svg` 与 `docs/assets/badges.svg`。
  - 扩充 `llms.txt` 为面向 AI 搜索引擎与大模型的结构化 GEO 索引；在 `pyproject.toml` 补充 `keywords`、`classifiers` 与 GitHub `urls` 元数据。

## 2026-12-29 (v0.2.0 — 纯 AI Agent 工具集架构重构)

- **彻底剥离传统软件外壳与内置 LLM API**：参照 `cad2sim` 架构，清理原有 `frontend/`（React 前端）、`backend/main.py`（FastAPI 常驻服务）、`llm_service.py`（内置大模型 API 调用）与 `asr_service.py`，重构为干净的 `talktostep` 纯工具集仓库（CLI + stdio MCP + `skills/talktostep/SKILL.md`）。
- **统一 34 工具目录（7 大领域）**：新增 `talktostep/runtime/tools.py`、`talktostep/runtime/mcp_server.py`（标准 JSON-RPC 2.0 `stdio` MCP）与 `talktostep/cli.py`，全面覆盖四步闭环。
- **新增双输出离线预览引擎（`talktostep/core/preview_gen.py`）**：静态四视图标注预览图（SVG + PNG）+ 单文件零网络离线 3D 交互 HTML。
- **公私数据严格隔离 + 本地工程 Git 管理**：新增 `workspaces/`（受 `.gitignore` 严格忽略）与 `talktostep/core/project_git.py`（支持本地独立 Git + Git LFS 与 `talktostep.lock.json`）。

## 2026-12-29 (v0.1.0 — 初始全栈 MVP)

- 完成 TalkToSTEP 初始 MVP：基于 `build123d` 的 STEP/IGES 只读解析、AST 白名单子进程沙箱、OCCT 布尔干涉检查、自动 2D 工程出图（DXF/SVG/PDF）与基础 MCP Server。
