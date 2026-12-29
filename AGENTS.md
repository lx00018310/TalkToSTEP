# AGENTS.md — TalkToSTEP 开发约定与完成标准

本文件为 TalkToSTEP 仓库唯一 AI 协作约束入口，不维护 `CLAUDE.md`、`cursor.md` 等工具专用重复文件。

## 一、顶层开发原则

1. **先思考，再编码**：不隐瞒假设与权衡；需求存在歧义时先澄清。
2. **纯工具集定位**：TalkToSTEP 严禁内置大模型 API 反调、严禁强依赖常驻 Web 服务；所有编排与推理均交由外部 AI Agent 通过 CLI 或 stdio MCP 完成。
3. **公私严格隔离**：主仓库只保留公开通用工具集、Skill、文档与测试；所有私有工程、客户模型、生成零件与工程图统一放在 `workspaces/<project_id>/`（`.gitignore` 严格忽略），并由工程内独立本地 Git + Git LFS 管理。
4. **中文优先与真实证据**：沟通、注释与关键日志使用简体中文；禁止用 Mock 或假成功冒充真实几何运算。

## 二、核心架构红线

1. **原模型只读**：导入到 `workspaces/<project_id>/original/` 的 `.step/.stp/.iges/.igs` 全流程只读，严禁覆写原文件。
2. **CAD Z-up 毫米坐标系硬约束**：几何解析、特征测量、沙箱建模脚本、双输出预览（静态多视角图 + 单文件离线 3D HTML）及 2D 工程图统一使用 **CAD 原生毫米 Z-up 右手坐标系**。
3. **沙箱安全与隔离边界**：所有 `build123d` 代码禁止在主进程直接 `exec()`；必须先通过 AST 导入/调用白名单校验，再在独立子进程中限时执行。
4. **双输出预览规范**：所有导入与建模版本必须同时提供静态多视角标注图（SVG/PNG，供 Agent 看图核验）与单文件零网络离线 3D 交互 HTML（供人工旋转/剖切/点选复制 ID）。
5. **本地工程 Git 隔离**：`talktostep/core/project_git.py` 只能管理 `workspaces/<project_id>/` 下的独立工程仓库，绝不允许修改外层 `TalkToSTEP` 工具仓。
6. **变更记录**：每次实质性代码改动后，须按日期倒序在 `CHANGELOG.md` 顶部补充记录。

## 三、本地开发与验证命令（Windows PowerShell）

```powershell
# 1. 创建 Python 3.11 虚拟环境并安装依赖
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"

# 2. 环境自检与工具列表
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli doctor
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool list

# 3. 启动 stdio MCP Server
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli mcp

# 4. 运行全量自动化测试
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -v
```

## 四、变更完成标准

每次变更收口前须依次完成：
1. 运行自动化测试确认全部通过。
2. 核对 `git status`、`git diff --check`，确保 `workspaces/` 下无任何私有数据、凭据或临时产物进入公开主仓库。
3. 更新 `CHANGELOG.md` 与对应 `docs/` 文档。
