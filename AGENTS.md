# AGENTS.md — TalkToSTEP 开发约定与完成标准

本文件为 TalkToSTEP 仓库唯一 AI 协作约束入口，不维护 `CLAUDE.md`、`cursor.md` 等工具专用重复文件。

## 一、顶层开发原则（全局优先）

1. **先思考，再编码**：不隐瞒假设与权衡；需求存在歧义时先澄清。
2. **简洁优先**：以最小必要实现解决问题，不做推测性抽象与过度封装。
3. **精准修改**：只修改与当前目标直接相关的文件；清理自己引入的未使用代码。
4. **目标驱动执行**：先明确验收标准与测试覆盖，再实现并运行真实校验。
5. **中文优先与真实证据**：沟通、注释与关键日志使用简体中文；禁止用 Mock、假成功或静默降级冒充真实几何运算或真实 LLM 输出。
6. **技术选型与演进原则**：
   - **启动期快速落地**：不预设固定语言，不做过度设计；优先选择最贴合核心场景、生态阻力最小、能最快落地可用功能的语言与技术栈。
   - **迭代期局部重构**：若特定模块出现性能瓶颈、运行时割裂或可维护性下降，且存在更契合的语言或技术栈时，主动提出局部重构或替换方案，而非盲目整仓重写。
   - **先确认后开工**：无论是新模块技术选型，还是迭代期的跨语言/跨技术栈局部重构，动手前均须简明给出首选方案、核心理由（必要时附 1 个备选对比）与影响范围，经确认后再实施。

## 二、核心架构边界与硬规范

1. **原模型只读**：
   - 用户导入的 `.step`/`.stp`/`.iges`/`.igs` 文件保存在会话工作区 `original/` 下，全流程只读，严禁覆写原文件。
   - 配套结构件与装配体导出均生成新文件，写入版本目录。
2. **CAD Z-up 毫米坐标系硬约束**：
   - 后端几何解析、选中元素坐标/法向量、沙箱建模脚本与导出 STEP/DXF 统一使用 **CAD 原生毫米 Z-up 右手坐标系**。
   - 导出给前端预览的 GLB 保留原始毫米坐标顶点，不做隐式 90° 旋转失真；前端 Three.js 视口统一采用 Z-up 相机与 XY 基准网格。
   - 逐面命名导出 GLB（Mesh 名称即为 `element_id`，如 `plane_001`、`hole_001`），保证前后端拓扑 ID 严格一致。
3. **沙箱安全与隔离边界**：
   - 大模型或用户提交的 `build123d` 代码禁止在 FastAPI 主进程直接 `exec()`。
   - 必须先经过 AST 导入/调用白名单校验，再在独立子进程中限时执行，捕获异常堆栈用于自愈重试（默认上限 3 次）。
4. **工作区与凭据隔离**：
   - 所有上传模型与运行产物统一存于 `backend/workspace/`（受 `.gitignore` 严格忽略，仅跟踪 `.gitkeep`）。
   - 严禁提交 `.env` 或真实 API Key；未配置 LLM Key 时必须清晰标识并仅允许显式选择“确定性参数化模板”模式。
5. **变更记录**：
   - 每次实质性代码改动后，须按日期倒序在 `CHANGELOG.md` 顶部补充记录。

## 三、本地开发与验证命令（Windows）

```powershell
# 1. 创建 Python 3.11 独立虚拟环境并安装依赖（推荐 uv）
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"

# 2. 启动后端服务（默认 127.0.0.1:8000）
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# 3. 启动 stdio MCP Server
.\.venv\Scripts\python.exe -X utf8 -m backend.mcp_server.server

# 4. 运行后端全量自动化测试
.\.venv\Scripts\python.exe -X utf8 -m pytest -v

# 5. 安装并构建/启动前端
Set-Location frontend
npm install
npm run build
npm run dev
```

## 四、变更完成标准

每次变更收口前须依次完成：
1. 运行 `pytest -v` 确认后端全量测试通过。
2. 涉及前端时运行 `npm run build` 确认 TypeScript 类型与 Vite 打包通过。
3. 核对 `git status`、`git diff --check`，确保无凭据、无临时产物进入版本控制。
4. 更新 `CHANGELOG.md` 与对应 `docs/` 文档。
