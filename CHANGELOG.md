# CHANGELOG

所有重要变更按日期倒序记录于本文件顶部。

## 2026-12-29

- 完成两项高优先级局部性能优化与单进程运行改造：
  - 将 `backend/core/sandbox.py` 升级为 AST 白名单校验 + 预热常驻独立子进程 Worker（隔离脚本 `stdout`、支持超时强杀自动重建与每 50 次自动轮换，消除单次 6–8 秒 OCCT 冷启动开销）。
  - 在 `backend/main.py` 接入 FastAPI `lifespan` 异步预热/优雅回收沙箱 Worker，并在检测到 `frontend/dist` 时自动挂载根路径静态站点，支持本地单进程直接访问。
  - 新增常驻 Worker 复用加速、死循环超时强杀恢复与单进程静态前端托管 3 项自动化测试。
- 同步全局“项目技术选型与演进规范”至 `AGENTS.md`，并在 `docs/ARCHITECTURE.md` 补充当前技术栈适配度评估与迭代期局部重构触发点。
- 完成 TalkToSTEP 全栈 MVP（Phase 1–4）落地与代码 Review 加固：
  - 后端几何内核：基于 `build123d 0.14` 实现 STEP/IGES 只读解析、平面与圆柱孔精确坐标提取、同轴半圆柱面自动合并、CAD Z-up 毫米逐面命名 GLB 导出及内置 NEMA17（42 步进电机）标准件样例。
  - 安全沙箱与自愈建模：实现 AST 白名单校验（拦截模块导入、危险内置符号引用与受限双下划线属性）+ 独立子进程限时沙箱执行器、OCCT 真实布尔交集干涉检查、装配体 STEP 导出、OpenAI-compatible 大模型参数解析/代码生成/最多 3 次异常自愈重试，以及确定性参数化模板生成（L 型支架、过渡板、法兰套板）。
  - 自动 2D 工程出图：基于 `build123d` HLR 四视图投影与 `ezdxf`/`reportlab`，生成 1:1 真实毫米比例 `.dxf`（分层 `VISIBLE`/`HIDDEN`/`CENTER`/`DIM`/`BORDER`）、高清 `.svg` 预览、支持简体中文标题栏的 `.pdf` 与一键 `.zip` 交付包。
  - MCP Server 与 Web API：基于 `mcp 2.x` (`MCPServer`) 提供 `inspect_step`、`build_part`、`check_interference`、`generate_drawing` 四个 stdio 工具；FastAPI 提供全套 REST API、历史版本回退、可选本地 Faster-Whisper ASR 与 WebSocket 实时状态推送。
  - 前端 3D 工作台：实现 React + Vite + TypeScript + Three.js Z-up 视口、面/孔高亮拾取、原模型实体/半透明/隐藏切换、Z 轴剖切、按住空格 Web Speech 语音输入、工程参数 JSON 微调表单、历史版本回退与 2D 工程图预览弹窗。
  - 自动化测试：新增 18 项端到端与单元/安全反例测试并通过全量验证。
- 初始化 TalkToSTEP Git 仓库（`main` 分支）与工程规范文件（`AGENTS.md`、`.gitignore`、`.gitattributes`、`LICENSE`、`.env.example`、`pyproject.toml`、`README.md`）。
- 新建 `docs/` 文档目录，归档项目开发实施计划 `docs/261229_TalkToSTEP_Local_Dev_Plan.md`，补充 `docs/00_INDEX.md` 与 `docs/ARCHITECTURE.md`。
