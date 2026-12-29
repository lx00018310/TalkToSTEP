# TalkToSTEP 系统架构（v0.2.0 纯 AI Agent 工具集）

## 1. 设计理念（参照 `cad2sim`）

TalkToSTEP 采用 **AI-Agent-Native 纯本地工具集架构**：
- **无内置大模型 API**：工具层不持有任何 API Key，不发任何外部 LLM 请求，推理、多模态理解（口述转写、手绘草图、截图标注）和 `build123d` 代码编写均由用户使用的 AI Agent 完成。
- **无常驻 Web 服务**：通过统一 CLI (`python -m talktostep.cli`) 与标准 `stdio MCP` 暴露 34 个 Schema 校验工具；人类视觉交互通过**单文件零网络离线 3D HTML**完成。
- **公私仓库彻底分离**：公开主仓库仅包含 `talktostep/`、`skills/`、`docs/`、`tests/`；所有私有项目数据保存在 `workspaces/<project_id>/`（主仓 `.gitignore` 严格忽略），并由工程内部的独立本地 Git + Git LFS 仓库进行版本控制。

## 2. 模块分层

```text
talktostep/
├── cli.py                   # CLI 入口（doctor / tool list|find|describe|call / mcp）
├── models.py                # 统一 Pydantic 几何、版本、预览、工程图数据契约
├── runtime/
│   ├── tools.py             # 34 工具注册表（JSON Schema 校验 + 统一 ok/error 响应）
│   └── mcp_server.py        # 标准 stdio MCP Server
└── core/
    ├── workspace.py         # workspaces/<project_id>/ 工程隔离与账本管理
    ├── project_git.py       # 私有工程独立本地 Git + Git LFS 版本管理
    ├── step_inspector.py    # STEP/IGES 只读解析、平面/孔提取、间距测量、区域查询
    ├── sample_parts.py      # 内置 NEMA17 42 步进电机标准件生成器
    ├── parametric.py        # 确定性参数化工业件模板（零 LLM）
    ├── sandbox.py           # AST 导入/调用白名单 + 预热常驻独立子进程沙箱
    ├── interference.py      # OCCT 真实布尔干涉检查、G01-G03 独立核验、多部件装配导出
    ├── preview_gen.py       # 双输出预览（四视图标注 SVG/PNG + 单文件离线 3D 交互 HTML）
    └── drawing_gen.py       # build123d HLR 1:1 四视图工程图（DXF/SVG/PDF/PNG）
```

## 3. 私有工程目录结构（`workspaces/<project_id>/`）

```text
workspaces/<project_id>/
├── .git/                    # 工程专属独立本地 Git 仓库（与主仓库完全隔离）
├── .gitignore               # 工程级忽略规则（排除缓存、密钥、临时文件）
├── .gitattributes           # Git LFS 规则（.step/.stp/.iges/.glb/.dxf/.pdf/.png/.html/.zip）
├── talktostep.yml           # 工程清单（原模型路径、当前激活版本、确认设计版本）
├── talktostep.lock.json     # 每次 project_commit 自动写入的工具版本与源码哈希锁
├── design.json              # 设计方案草案与冻结确认版本
├── original/                # 只读原模型（*.step / original.glb / inspection.json）
├── parts/rev_001/           # 每次建模的完整版本快照（code.py / part.step / part.glb / assembly.step / metadata.json）
├── previews/                # 双输出预览（*_preview.svg / *_preview.png / *_3d_viewer.html）
├── drawings/drw_001_rev_001/# 2D 工程图（drawing.dxf / drawing.svg / drawing.pdf / drawing.png）
├── deliveries/              # 最终装配体与 ZIP 交付包
└── .talktostep/             # 内部账本（requirements.json / questions.json / revisions.json / drawings.json）
```
