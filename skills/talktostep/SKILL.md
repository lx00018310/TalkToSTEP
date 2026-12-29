---
name: talktostep
description: 操作 TalkToSTEP 工业三维建模与工程图工具集，在仓内 workspaces/ 下完成从 STEP/IGES 只读导入、多模态需求对齐、双输出预览、沙箱迭代建模、独立干涉审查到 2D 工程图交付与本地 Git 版本管理的完整闭环。
---

# TalkToSTEP Agent 操作技能

完整入门、工作区隔离与 34 个工具索引见 [`README.md`](../../README.md) 与 [`docs/TOOLS.md`](../../docs/TOOLS.md)。

## 核心红线

1. **公私严格隔离**：主仓库仅存放通用工具集；所有真实私有模型、图纸与交付物必须创建于本仓库 `workspaces/<project_id>/` 下（受 `.gitignore` 严格忽略），并用 `project_init` / `project_commit` / `project_tag` 在工程目录内部维护独立本地 Git 仓库。
2. **原模型只读**：`original/` 下的 `.step/.stp/.iges/.igs` 严禁覆写；每次建模均产出独立版本目录 `parts/rev_xxx/`。
3. **CAD Z-up 毫米坐标系**：所有解析坐标、法向量、沙箱建模脚本、双输出预览与 2D 工程图统一使用 CAD 原生毫米 Z-up 右手坐标系。
4. **先核几何不盲猜**：调用 `import_model` 后，先看静态多视角标注图（`*_preview.png/svg`）并调用 `inspect_elements` / `measure_geometry` / `query_region` 核对真实尺寸；遇到缺失尺寸或配合歧义先调用 `add_question`，获用户答复后 `resolve_question` 并 `propose_design` → `confirm_design`。
5. **双输出交互闭环**：每次 `import_model`、`build_part`、`build_parametric_part`、`export_assembly` 都会自动产出：
   - 静态四视图标注图（`*_preview.svg` / `*_preview.png`）供 Agent 与用户直接看图自检；
   - 单文件离线 3D 交互 HTML（`*_3d_viewer.html`）供用户浏览器双击打开旋转/剖切/点选面孔并复制元素 ID 回传。
6. **独立审查门禁**：建模完成后必须核验 `check_interference` / `verify_part`；发现真实实体干涉时禁止宣称定稿，须调整参数或代码重新迭代。

## 标准四步工作流

1. **第一步（导入模型）**：`check_environment` → `create_project` → `import_model`（或 `load_sample_model`）→ `inspect_elements` / `measure_geometry`。
2. **第二步（口述/画图/点选对齐）**：`upsert_requirement` → `add_question` / `resolve_question` → `propose_design` → `confirm_design`。
3. **第三步（生成部件并反复修改）**：`build_part`（或 `build_parametric_part`）→ 查看双输出预览 + `verify_part` → 收到用户反馈后反复调用 `build_part` 迭代（必要时 `restore_revision` 回滚或 `export_assembly` 组装多部件）。
4. **第四步（生成工程图与版本归档）**：`generate_drawing` → `export_delivery_bundle` → `project_commit` / `project_tag`。
