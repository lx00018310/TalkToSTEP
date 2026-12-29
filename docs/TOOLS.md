# TalkToSTEP 统一工具清单（34 Tools · 7 Domains）

所有工具均可通过 CLI（`python -B -X utf8 -m talktostep.cli tool call <name> --args '{...}'`）或 `stdio MCP` 调用，完整 JSON Schema 可随时通过 `talktostep.cli tool describe <name>` 查询。

## 1. 环境与发现（3）
- `check_environment`：检测 Python、`build123d`/OCCT、`ezdxf`、`trimesh`、`reportlab`、`Pillow`、Git 与 Git LFS 就绪状态。
- `find_tools(query)`：按中英文关键词检索工具。
- `describe_tool(tool_id)`：查看指定工具的完整 JSON Schema 输入契约。

## 2. 工作区与本地 Git（10）
- `list_projects()`：列出 `workspaces/` 下全部私有工程及本地 Git 状态。
- `create_project(project_id, name?, description?, init_git?)`：创建隔离私有工程并默认初始化独立本地 Git 仓库。
- `get_context(project_id)`：读取工程全貌（原模型摘要、需求数、未决问题、确认设计、最新版本、最新工程图与 Git 状态）。
- `project_init(project_id)`：初始化工程内独立本地 Git + Git LFS 仓库。
- `project_status(project_id)`：查看工程 Git HEAD、未提交变更与标签。
- `project_commit(project_id, message, base_head?)`：写入 `talktostep.lock.json` 并提交工程快照到本地 Git。
- `project_history(project_id)`：列出工程本地 Git 提交历史（最近 50 条）。
- `project_diff(project_id, before, after)`：对比两个本地 Git 提交或标签的文件与设计配置差异。
- `project_tag(project_id, tag, base_head)`：为已提交的里程碑版本打标签。
- `project_restore(project_id, ref, new_project_id)`：将历史提交/标签恢复为同级新工程目录（不覆写原工程）。

## 3. 第一步：模型导入与几何核验（5）
- `import_model(project_id, file_path)`：只读导入 `.step/.stp/.iges/.igs`，提取平面与圆柱孔并自动生成双输出预览。
- `load_sample_model(project_id, sample_name?)`：生成并导入内置 `nema17`（42 步进电机）样例模型及双输出预览。
- `inspect_elements(project_id, kind?, ids?, min_area?, min_diameter?, max_diameter?, offset?, limit?)`：筛选分页查看平面/孔位毫米坐标与法向。
- `measure_geometry(project_id, element_a, element_b)`：精确测量任意两特征间的毫米中心距、孔距、平行面间距、夹角与同轴性。
- `query_region(project_id, min_x?, max_x?, min_y?, max_y?, min_z?, max_z?)`：查询落在指定 3D 包围盒内的特征。

## 4. 第二步：交互对齐与设计账本（6）
- `upsert_requirement(project_id, summary, id?, source_type?, selected_element_ids?, attachments?, status?)`：记录来自口述/草图/标注/点选的需求。
- `list_requirements(project_id)`：列出已登记需求。
- `add_question(project_id, question, target?, default_assumption?)`：记录缺失尺寸或配合歧义，避免盲猜。
- `resolve_question(project_id, question_id, answer)`：记录用户答复并关闭问题。
- `propose_design(project_id, spec, note?)`：暂存结构化设计草案供确认。
- `confirm_design(project_id, revision)`：冻结确认指定版本设计方案。

## 5. 第三步：建模、预览与迭代（6）
- `build_part(project_id, code, part_id?, part_name?, selected_element_ids?, params?, notes?, timeout_seconds?)`：在 AST 白名单独立子进程沙箱中执行 `build123d` 代码（赋值给 `result`），产出版本化 STEP/GLB/装配体、干涉报告与双输出预览。
- `build_parametric_part(project_id, part_id?, selected_element_ids?, params?, timeout_seconds?)`：调用确定性工业参数化模板生成 L 型支架/过渡板/法兰套。
- `list_revisions(project_id)`：列出全部零件建模版本历史。
- `restore_revision(project_id, revision_id)`：将当前激活版本切换/回滚至指定历史版本。
- `export_assembly(project_id, revision_ids, assembly_name?, include_original?)`：合并原模型与多个零件版本为多部件装配体 STEP 与双输出预览。
- `render_preview(project_id, revision_id?, include_original?, highlight_element_ids?)`：按需重绘静态多视角标注图与离线 3D 交互 HTML。

## 6. 独立几何审查（2）
- `check_interference(project_id, revision_id, other_revision_id?, tolerance_mm3?)`：执行真实 OCCT 布尔交集干涉检查。
- `verify_part(project_id, revision_id, tolerance_mm3?)`：执行 G01 实体有效性、G02 包围盒与 G03 布尔干涉三项独立门禁审查。

## 7. 第四步：工程图与交付（2）
- `generate_drawing(project_id, revision_id?, title?, paper_size?)`：生成 1:1 HLR 四视图工程图（DXF/SVG/PDF/PNG）。
- `export_delivery_bundle(project_id, revision_id?)`：打包 STEP、装配体、建模代码、双输出预览与 2D 工程图为 ZIP 交付包。
