"""Unified Tool Catalog for TalkToSTEP: discovery, schema validation, and execution for CLI and stdio MCP."""

from __future__ import annotations

import datetime as dt
import importlib.util
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import jsonschema

from talktostep import __version__
from talktostep.core.project_git import execute_git_action
from talktostep.core.workspace import ProjectManager, ProjectWorkspace
from talktostep.models import DrawingRecord, InterferenceReport, ParametricSpec, PartRevisionRecord


@dataclass
class ToolEntry:
    descriptor: dict[str, Any]
    handler: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    keywords: list[str] = field(default_factory=list)


def ok_response(
    summary: str,
    data: dict[str, Any],
    *,
    artifacts: list[dict[str, Any]] | None = None,
    issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": "ok",
        "summary": summary,
        "data": data,
        "artifacts": artifacts or [],
        "issues": issues or [],
    }


def error_response(
    summary: str,
    code: str = "TOOL_ERROR",
    *,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "status": "error",
        "summary": summary,
        "data": data or {},
        "artifacts": [],
        "issues": [{"code": code, "severity": "error", "message": summary}],
    }


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _run_ver(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            return proc.stdout.strip().splitlines()[0]
    except Exception:
        return None
    return None


def probe_environment() -> dict[str, Any]:
    """检测 Python、build123d/OCCT、ezdxf、trimesh、reportlab、Pillow、Git、Git LFS 与 MCP 就绪状态。"""
    modules = {
        "build123d": _has_module("build123d"),
        "OCP": _has_module("OCP"),
        "trimesh": _has_module("trimesh"),
        "ezdxf": _has_module("ezdxf"),
        "reportlab": _has_module("reportlab"),
        "PIL": _has_module("PIL"),
        "mcp": _has_module("mcp"),
        "yaml": _has_module("yaml"),
        "jsonschema": _has_module("jsonschema"),
    }
    git_ver = _run_ver(["git", "--version"])
    lfs_ver = _run_ver(["git", "lfs", "version"])

    missing: list[dict[str, str]] = []
    for mod in ("build123d", "trimesh", "ezdxf", "reportlab", "mcp"):
        if not modules[mod]:
            missing.append(
                {
                    "capability": f"核心模块 {mod}",
                    "missing": mod,
                    "remediation": "请使用 Python 3.11 虚拟环境执行 pip install -e .",
                }
            )
    if not modules["PIL"]:
        missing.append(
            {
                "capability": "PNG 静态预览光栅化（SVG 与离线 HTML 仍可用）",
                "missing": "pillow",
                "remediation": "pip install pillow",
            }
        )
    if not git_ver:
        missing.append(
            {
                "capability": "workspaces 私有工程本地 Git 版本管理",
                "missing": "git",
                "remediation": "请安装 Git 并加入 PATH",
            }
        )

    return {
        "tool": "TalkToSTEP",
        "version": __version__,
        "python": platform.python_version(),
        "python_executable": sys.executable,
        "modules": modules,
        "git": git_ver,
        "git_lfs": lfs_ver,
        "ready": all(modules[m] for m in ("build123d", "trimesh", "ezdxf", "reportlab")),
        "missing_capabilities": missing,
    }


def _resolve_ws(args: dict[str, Any], ctx: dict[str, Any]) -> ProjectWorkspace:
    if "ws" in ctx and isinstance(ctx["ws"], ProjectWorkspace):
        return ctx["ws"]
    pm: ProjectManager | None = ctx.get("pm")
    if pm is None:
        raise ValueError("缺少工作区上下文 ProjectManager")
    pid = args.get("project_id")
    if not pid:
        raise ValueError("请提供 project_id（可先调用 list_projects 或 create_project）")
    return pm.get_workspace(str(pid))


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class ToolCatalog:
    """统一管理 TalkToSTEP 全部 34 个 AI Agent 工具。"""

    def __init__(self) -> None:
        self._entries: dict[str, ToolEntry] = {}
        self._register_all()

    def _add(
        self,
        *,
        name: str,
        domain: str,
        description: str,
        properties: dict[str, Any] | None = None,
        required: list[str] | None = None,
        handler: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
        keywords: list[str] | None = None,
    ) -> None:
        schema = {
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        }
        descriptor = {
            "name": name,
            "domain": domain,
            "description": description,
            "inputSchema": schema,
        }
        self._entries[name] = ToolEntry(
            descriptor=descriptor,
            handler=handler,
            keywords=keywords or [],
        )

    def all_descriptors(self) -> list[dict[str, Any]]:
        return [entry.descriptor for entry in self._entries.values()]

    def list_tools_grouped(self) -> dict[str, Any]:
        grouped: dict[str, list[dict[str, str]]] = {}
        for entry in self._entries.values():
            d = entry.descriptor
            grouped.setdefault(d["domain"], []).append(
                {"name": d["name"], "description": d["description"]}
            )
        return ok_response(
            f"TalkToSTEP 共注册 {len(self._entries)} 个工具（{len(grouped)} 个领域）",
            {"total": len(self._entries), "domains": grouped},
        )

    def call_tool(
        self,
        tool_id: str,
        args: dict[str, Any] | None = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = self._entries.get(tool_id)
        if entry is None:
            return error_response(f"未知工具: {tool_id}", code="TOOL_NOT_FOUND")
        payload = args or {}
        try:
            jsonschema.validate(instance=payload, schema=entry.descriptor["inputSchema"])
        except jsonschema.ValidationError as exc:
            return error_response(f"参数校验失败 ({tool_id}): {exc.message}", code="INVALID_ARGS")
        try:
            return entry.handler(payload, ctx or {})
        except Exception as exc:
            return error_response(f"工具执行失败 ({tool_id}): {exc}", code="EXECUTION_ERROR")

    # =========================================================================
    # Register 34 Tools Across 7 Domains
    # =========================================================================
    def _register_all(self) -> None:
        STR = {"type": "string"}
        NUM = {"type": "number"}
        INT = {"type": "integer"}
        BOOL = {"type": "boolean"}
        STR_LIST = {"type": "array", "items": STR}
        PID_PROP = {"project_id": {"type": "string", "description": "workspaces/ 下的工程 ID"}}

        # ---------------------------------------------------------------------
        # 1. Environment & Discovery (3)
        # ---------------------------------------------------------------------
        self._add(
            name="check_environment",
            domain="1_environment_and_discovery",
            description="检查 Python、build123d/OCCT、ezdxf、trimesh、reportlab、Pillow、Git 与 Git LFS 就绪状态。",
            handler=lambda _a, _c: ok_response("环境检查完成", probe_environment()),
            keywords=["doctor", "env", "环境", "依赖", "occt", "git"],
        )

        def _find_tools(a: dict[str, Any], _c: dict[str, Any]) -> dict[str, Any]:
            q = str(a.get("query", "")).strip().lower()
            matches = []
            for entry in self._entries.values():
                d = entry.descriptor
                hay = " ".join([d["name"], d["domain"], d["description"], *entry.keywords]).lower()
                if not q or q in hay:
                    matches.append({"name": d["name"], "domain": d["domain"], "description": d["description"]})
            return ok_response(f"匹配到 {len(matches)} 个工具", {"query": q, "tools": matches})

        self._add(
            name="find_tools",
            domain="1_environment_and_discovery",
            description="按中英文关键词检索 TalkToSTEP 工具。",
            properties={"query": STR},
            required=["query"],
            handler=_find_tools,
            keywords=["search", "find", "检索", "工具"],
        )

        def _describe_tool(a: dict[str, Any], _c: dict[str, Any]) -> dict[str, Any]:
            tid = str(a["tool_id"])
            entry = self._entries.get(tid)
            if not entry:
                return error_response(f"未找到工具: {tid}", code="TOOL_NOT_FOUND")
            return ok_response(f"工具契约: {tid}", entry.descriptor)

        self._add(
            name="describe_tool",
            domain="1_environment_and_discovery",
            description="查看指定工具的完整 JSON Schema 输入契约。",
            properties={"tool_id": STR},
            required=["tool_id"],
            handler=_describe_tool,
            keywords=["schema", "describe", "契约", "参数"],
        )

        # ---------------------------------------------------------------------
        # 2. Workspace & Local Git Lifecycle (10)
        # ---------------------------------------------------------------------
        def _list_projects(_a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            pm: ProjectManager = c["pm"]
            projects = pm.list_projects()
            return ok_response(f"workspaces 下共有 {len(projects)} 个工程", {"workspace_root": str(pm.root), "projects": projects})

        self._add(
            name="list_projects",
            domain="2_workspace_and_git",
            description="列出 workspaces/ 目录下的全部私有工程及本地 Git 状态。",
            handler=_list_projects,
            keywords=["projects", "workspace", "工程列表"],
        )

        def _create_project(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            pm: ProjectManager = c["pm"]
            ws = pm.create_project(a["project_id"], name=a.get("name"), description=a.get("description", ""))
            git_info = None
            if a.get("init_git", True):
                try:
                    git_info = execute_git_action(ws, "init", {})
                except Exception as exc:
                    git_info = {"warning": str(exc)}
            return ok_response(
                f"已创建工程 {ws.root.name}",
                {"project_id": ws.root.name, "root": str(ws.root), "manifest": ws.load_manifest(), "git": git_info},
            )

        self._add(
            name="create_project",
            domain="2_workspace_and_git",
            description="在 workspaces/<project_id>/ 创建隔离私有工程目录，默认同时初始化独立本地 Git 仓库。",
            properties={
                "project_id": STR,
                "name": STR,
                "description": STR,
                "init_git": BOOL,
            },
            required=["project_id"],
            handler=_create_project,
            keywords=["create", "new", "创建工程", "工作区"],
        )

        def _get_context(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            ws = _resolve_ws(a, c)
            insp = ws.load_inspection()
            revs = ws.list_revisions()
            drawings = ws.list_drawings()
            reqs = ws.list_requirements()
            questions = ws.list_questions()
            design = ws.load_design()
            git_status = None
            if (ws.root / ".git").is_dir():
                try:
                    git_status = execute_git_action(ws, "status", {})
                except Exception:
                    git_status = None
            return ok_response(
                f"工程 {ws.root.name} 当前上下文",
                {
                    "project_id": ws.root.name,
                    "root": str(ws.root),
                    "manifest": ws.load_manifest(),
                    "original_inspection_summary": {
                        "source_filename": insp.source_filename,
                        "bbox": insp.bbox.model_dump(),
                        "plane_count": len(insp.planes),
                        "hole_count": len(insp.holes),
                    }
                    if insp
                    else None,
                    "requirements_count": len(reqs),
                    "open_questions": [q for q in questions if q.get("status") == "open"],
                    "confirmed_design_revision": design.get("confirmed_revision"),
                    "revisions_count": len(revs),
                    "latest_revision": revs[-1].model_dump() if revs else None,
                    "drawings_count": len(drawings),
                    "latest_drawing": drawings[-1].model_dump() if drawings else None,
                    "git": git_status,
                },
            )

        self._add(
            name="get_context",
            domain="2_workspace_and_git",
            description="读取工程全貌：已导入原模型摘要、需求与未决问题、当前确认设计、最新零件版本、工程图与本地 Git 状态。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=_get_context,
            keywords=["context", "status", "上下文", "工程状态"],
        )

        def _git_handler(action: str):
            def _run(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
                ws = _resolve_ws(a, c)
                target = None
                if action == "restore":
                    pm: ProjectManager = c["pm"]
                    target = pm.root / str(a["new_project_id"])
                res = execute_git_action(ws, action, a, target=target)
                return ok_response(f"本地工程 Git {action} 完成", res)
            return _run

        self._add(
            name="project_init",
            domain="2_workspace_and_git",
            description="为 workspaces/<project_id>/ 初始化独立本地 Git + Git LFS 仓库（绝不修改主工具仓库）。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=_git_handler("init"),
            keywords=["git", "init", "lfs", "初始化仓库"],
        )
        self._add(
            name="project_status",
            domain="2_workspace_and_git",
            description="查看私有工程独立本地 Git 仓库的 HEAD、未提交变更与标签。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=_git_handler("status"),
            keywords=["git", "status", "变更状态"],
        )
        self._add(
            name="project_commit",
            domain="2_workspace_and_git",
            description="将当前工程的私有模型、参数、预览与工程图快照提交到工程本地 Git 仓库。",
            properties={**PID_PROP, "message": STR, "base_head": {"type": ["string", "null"]}},
            required=["project_id", "message"],
            handler=_git_handler("commit"),
            keywords=["git", "commit", "提交", "版本快照"],
        )
        self._add(
            name="project_history",
            domain="2_workspace_and_git",
            description="查看私有工程本地 Git 提交历史（最近 50 条）。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=_git_handler("history"),
            keywords=["git", "log", "history", "提交历史"],
        )
        self._add(
            name="project_diff",
            domain="2_workspace_and_git",
            description="对比私有工程两个本地 Git 提交或标签之间的文件与设计配置差异。",
            properties={**PID_PROP, "before": STR, "after": STR},
            required=["project_id", "before", "after"],
            handler=_git_handler("diff"),
            keywords=["git", "diff", "版本对比"],
        )
        self._add(
            name="project_tag",
            domain="2_workspace_and_git",
            description="在私有工程本地 Git 仓库为当前已提交的里程碑版本打标签。",
            properties={**PID_PROP, "tag": STR, "base_head": STR},
            required=["project_id", "tag", "base_head"],
            handler=_git_handler("tag"),
            keywords=["git", "tag", "里程碑标签"],
        )
        self._add(
            name="project_restore",
            domain="2_workspace_and_git",
            description="从历史提交或标签恢复出一个全新的同级工程目录（不覆盖原工程）。",
            properties={**PID_PROP, "ref": STR, "new_project_id": STR},
            required=["project_id", "ref", "new_project_id"],
            handler=_git_handler("restore"),
            keywords=["git", "restore", "恢复历史工程"],
        )

        # ---------------------------------------------------------------------
        # 3. Step 1: Model Ingestion & Inspection (5)
        # ---------------------------------------------------------------------
        def _import_model(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.preview_gen import generate_dual_previews
            from talktostep.core.step_inspector import inspect_step_file

            ws = _resolve_ws(a, c)
            pm: ProjectManager = c["pm"]
            dest_step = pm.copy_into_original(ws, Path(a["file_path"]))
            glb_path = ws.original_dir / "original.glb"
            insp = inspect_step_file(dest_step, export_glb_path=glb_path)
            ws.save_inspection(insp)
            previews = generate_dual_previews(
                original_glb_path=glb_path,
                elements=[*insp.planes, *insp.holes],
                output_dir=ws.previews_dir,
                prefix="original",
                title=f"{ws.root.name} · 原模型 {dest_step.name}",
                subtitle=f"平面 {len(insp.planes)} 个 · 圆柱孔 {len(insp.holes)} 个",
            )
            return ok_response(
                f"已只读导入原模型 {dest_step.name}，提取 {len(insp.planes)} 个平面与 {len(insp.holes)} 个圆柱孔，并生成双输出预览",
                {
                    "original_step_path": str(dest_step),
                    "original_glb_path": str(glb_path),
                    "bbox": insp.bbox.model_dump(),
                    "plane_count": len(insp.planes),
                    "hole_count": len(insp.holes),
                    "top_planes": [p.model_dump() for p in insp.planes[:8]],
                    "holes": [h.model_dump() for h in insp.holes[:16]],
                    "previews": previews.model_dump(),
                },
                artifacts=[
                    {"kind": "preview_svg", "path": previews.static_svg_path},
                    *([{"kind": "preview_png", "path": previews.static_png_path}] if previews.static_png_path else []),
                    {"kind": "interactive_3d_html", "path": previews.interactive_html_path},
                ],
            )

        self._add(
            name="import_model",
            domain="3_model_ingestion_and_inspection",
            description="第一步：只读导入 .step/.stp/.iges/.igs 中间格式三维模型，提取毫米 Z-up 平面/孔位特征，并自动生成静态多视角标注图与单文件离线 3D 交互 HTML。",
            properties={**PID_PROP, "file_path": STR},
            required=["project_id", "file_path"],
            handler=_import_model,
            keywords=["import", "step", "iges", "导入模型", "解析", "预览"],
        )

        def _load_sample_model(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.sample_parts import generate_sample_step

            ws = _resolve_ws(a, c)
            sample_name = str(a.get("sample_name", "nema17"))
            sample_path = ws.original_dir / f"{sample_name}.step"
            generate_sample_step(sample_name, sample_path)
            return _import_model({"project_id": ws.root.name, "file_path": str(sample_path)}, c)

        self._add(
            name="load_sample_model",
            domain="3_model_ingestion_and_inspection",
            description="生成并导入内置标准工业件 STEP 样例（如 nema17 42 步进电机），自动完成几何解析与双输出预览。",
            properties={**PID_PROP, "sample_name": {"type": "string", "enum": ["nema17", "nema17_motor", "42_motor"]}},
            required=["project_id"],
            handler=_load_sample_model,
            keywords=["sample", "nema17", "样例", "步进电机"],
        )

        def _inspect_elements(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            ws = _resolve_ws(a, c)
            insp = ws.load_inspection()
            if insp is None:
                raise ValueError("尚未导入原模型，请先调用 import_model 或 load_sample_model")
            kind = a.get("kind", "all")
            items = []
            if kind in ("all", "plane"):
                items.extend(insp.planes)
            if kind in ("all", "hole"):
                items.extend(insp.holes)
            if a.get("ids"):
                wanted = set(a["ids"])
                items = [e for e in items if e.id in wanted]
            if a.get("min_area") is not None:
                items = [e for e in items if e.area >= float(a["min_area"])]
            if a.get("min_diameter") is not None:
                items = [e for e in items if (e.diameter or 0.0) >= float(a["min_diameter"])]
            if a.get("max_diameter") is not None:
                items = [e for e in items if e.diameter is not None and e.diameter <= float(a["max_diameter"])]
            offset = int(a.get("offset", 0))
            limit = int(a.get("limit", 30))
            page = items[offset : offset + limit]
            return ok_response(
                f"共匹配 {len(items)} 个特征，返回第 {offset + 1}..{offset + len(page)} 项",
                {"total": len(items), "offset": offset, "elements": [e.model_dump() for e in page]},
            )

        self._add(
            name="inspect_elements",
            domain="3_model_ingestion_and_inspection",
            description="按类型（plane/hole）、面积、孔径或 ID 过滤并分页查看原模型的精确毫米几何特征。",
            properties={
                **PID_PROP,
                "kind": {"type": "string", "enum": ["all", "plane", "hole"]},
                "ids": STR_LIST,
                "min_area": NUM,
                "min_diameter": NUM,
                "max_diameter": NUM,
                "offset": INT,
                "limit": INT,
            },
            required=["project_id"],
            handler=_inspect_elements,
            keywords=["inspect", "plane", "hole", "查询特征", "平面", "孔位"],
        )

        def _measure_geometry(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.step_inspector import measure_elements

            ws = _resolve_ws(a, c)
            insp = ws.load_inspection()
            if insp is None:
                raise ValueError("尚未导入原模型")
            ea = insp.element_map.get(a["element_a"])
            eb = insp.element_map.get(a["element_b"])
            if ea is None or eb is None:
                raise ValueError(f"元素 ID 不存在: {a['element_a']} / {a['element_b']}")
            res = measure_elements(ea, eb)
            return ok_response(
                f"测量 {ea.id} ↔ {eb.id}: 中心距 {res['center_distance_mm']} mm，夹角 {res['angle_deg']}°",
                res,
            )

        self._add(
            name="measure_geometry",
            domain="3_model_ingestion_and_inspection",
            description="精确测量原模型任意两个几何特征（平面或孔）之间的毫米距离、孔距、面间距、法向夹角与同轴关系。",
            properties={**PID_PROP, "element_a": STR, "element_b": STR},
            required=["project_id", "element_a", "element_b"],
            handler=_measure_geometry,
            keywords=["measure", "distance", "pitch", "测量", "孔距", "间距"],
        )

        def _query_region(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.step_inspector import query_elements_in_region

            ws = _resolve_ws(a, c)
            insp = ws.load_inspection()
            if insp is None:
                raise ValueError("尚未导入原模型")
            matched = query_elements_in_region([*insp.planes, *insp.holes], a)
            return ok_response(
                f"区域内命中 {len(matched)} 个几何特征",
                {"count": len(matched), "elements": [e.model_dump() for e in matched]},
            )

        self._add(
            name="query_region",
            domain="3_model_ingestion_and_inspection",
            description="按三维毫米包围盒范围查询落在该区域内的所有平面与圆柱孔。",
            properties={
                **PID_PROP,
                "min_x": NUM,
                "max_x": NUM,
                "min_y": NUM,
                "max_y": NUM,
                "min_z": NUM,
                "max_z": NUM,
            },
            required=["project_id"],
            handler=_query_region,
            keywords=["region", "bbox", "区域查询", "范围"],
        )

        # ---------------------------------------------------------------------
        # 4. Step 2: Interactive Alignment, Requirements & Design Ledger (6)
        # ---------------------------------------------------------------------
        self._add(
            name="upsert_requirement",
            domain="4_requirements_and_design",
            description="第二步：记录或更新来自口述、手绘草图、截图标注或 3D 点选的结构化设计需求。",
            properties={
                **PID_PROP,
                "id": STR,
                "summary": STR,
                "source_type": {"type": "string", "enum": ["oral", "sketch", "annotation", "doc"]},
                "selected_element_ids": STR_LIST,
                "attachments": STR_LIST,
                "status": {"type": "string", "enum": ["active", "superseded", "done"]},
            },
            required=["project_id", "summary"],
            handler=lambda a, c: ok_response("已登记设计需求", _resolve_ws(a, c).upsert_requirement(a)),
            keywords=["requirement", "oral", "sketch", "需求", "口述", "草图"],
        )

        self._add(
            name="list_requirements",
            domain="4_requirements_and_design",
            description="列出工程中所有已登记的设计需求与锚定元素。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=lambda a, c: ok_response(
                "需求列表", {"requirements": _resolve_ws(a, c).list_requirements()}
            ),
            keywords=["requirements", "需求列表"],
        )

        self._add(
            name="add_question",
            domain="4_requirements_and_design",
            description="记录建模前需要用户确认的尺寸、配合、工艺或安装方向歧义，避免 AI 盲猜。",
            properties={**PID_PROP, "question": STR, "target": STR, "default_assumption": STR},
            required=["project_id", "question"],
            handler=lambda a, c: ok_response(
                "已记录待确认问题",
                _resolve_ws(a, c).add_question(a["question"], a.get("target", ""), a.get("default_assumption", "")),
            ),
            keywords=["question", "ambiguity", "待确认", "歧义"],
        )

        self._add(
            name="resolve_question",
            domain="4_requirements_and_design",
            description="将用户对某项工程问题的答复写入账本并标记为已解决。",
            properties={**PID_PROP, "question_id": STR, "answer": STR},
            required=["project_id", "question_id", "answer"],
            handler=lambda a, c: ok_response(
                f"已解决问题 {a['question_id']}",
                _resolve_ws(a, c).resolve_question(a["question_id"], a["answer"]),
            ),
            keywords=["resolve", "answer", "确认问题"],
        )

        self._add(
            name="propose_design",
            domain="4_requirements_and_design",
            description="提交结构化设计方案草案（目标部件、锚定元素、关键尺寸与配合约束）供用户确认。",
            properties={**PID_PROP, "spec": {"type": "object"}, "note": STR},
            required=["project_id", "spec"],
            handler=lambda a, c: ok_response(
                "已暂存设计方案草案",
                _resolve_ws(a, c).propose_design(a["spec"], a.get("note", "")),
            ),
            keywords=["propose", "design", "草案", "方案确认"],
        )

        self._add(
            name="confirm_design",
            domain="4_requirements_and_design",
            description="在用户明确批准后，冻结确认指定版本的设计方案。",
            properties={**PID_PROP, "revision": STR},
            required=["project_id", "revision"],
            handler=lambda a, c: ok_response(
                f"已确认设计方案 {a['revision']}",
                _resolve_ws(a, c).confirm_design(a["revision"]),
            ),
            keywords=["confirm", "design", "确认设计"],
        )

        # ---------------------------------------------------------------------
        # 5. Step 3: Part/Assembly Build, Preview & Iteration (6)
        # ---------------------------------------------------------------------
        def _execute_build_common(
            ws: ProjectWorkspace,
            *,
            part_id: str,
            part_name: str,
            code: str,
            builder: str,
            selected_element_ids: list[str],
            params: dict[str, Any],
            notes: str,
            timeout_seconds: int,
        ) -> dict[str, Any]:
            from talktostep.core.interference import check_step_interference, export_assembly_step
            from talktostep.core.preview_gen import generate_dual_previews
            from talktostep.core.sandbox import execute_build123d_in_sandbox

            orig_step = ws.original_step_path()
            insp = ws.load_inspection()
            model_bbox = insp.bbox.model_dump() if insp else {
                "min_x": 0.0, "min_y": 0.0, "min_z": 0.0,
                "max_x": 0.0, "max_y": 0.0, "max_z": 0.0,
                "size_x": 0.0, "size_y": 0.0, "size_z": 0.0,
                "center": [0.0, 0.0, 0.0],
            }
            selected_dicts: list[dict[str, Any]] = []
            if insp:
                for eid in selected_element_ids:
                    if eid in insp.element_map:
                        selected_dicts.append(insp.element_map[eid].model_dump())

            rev_id = ws.next_revision_id()
            rev_dir = ws.parts_dir / rev_id
            rev_dir.mkdir(parents=True, exist_ok=True)
            code_path = rev_dir / "code.py"
            code_path.write_text(code, encoding="utf-8")

            sb = execute_build123d_in_sandbox(
                code=code,
                original_step_path=orig_step,
                model_bbox=model_bbox,
                selected_elements=selected_dicts,
                params=params,
                output_dir=rev_dir,
                timeout_seconds=timeout_seconds,
                node_name=part_id,
            )
            if not sb.success or sb.part_step_path is None or sb.part_glb_path is None or sb.part_bbox is None:
                return error_response(
                    f"沙箱建模失败 ({rev_id})，请根据异常堆栈修正 build123d 代码后重试",
                    code="SANDBOX_BUILD_FAILED",
                    data={"revision_id": rev_id, "error": sb.error, "stdout": sb.stdout, "duration_ms": sb.duration_ms},
                )

            assembly_path: Path | None = None
            if orig_step is not None:
                interference = check_step_interference(orig_step, sb.part_step_path)
                assembly_path = rev_dir / "assembly.step"
                export_assembly_step(orig_step, [(part_id, sb.part_step_path)], assembly_path)
            else:
                interference = InterferenceReport(
                    has_interference=False,
                    interference_volume_mm3=0.0,
                    summary="未导入参考原模型，跳过与原模型的布尔干涉检查。",
                )

            previews = generate_dual_previews(
                original_glb_path=ws.original_glb_path(),
                part_glb_paths=[(part_id, sb.part_glb_path)],
                elements=[*(insp.planes if insp else []), *(insp.holes if insp else [])],
                highlight_ids=selected_element_ids,
                output_dir=ws.previews_dir,
                prefix=rev_id,
                title=f"{ws.root.name} · {rev_id} ({part_name})",
                subtitle=f"体积 {sb.volume_mm3:.1f} mm³ · {('干涉警告' if interference.has_interference else '零干涉')}",
                interference_summary=interference.summary,
            )

            record = PartRevisionRecord(
                revision_id=rev_id,
                part_id=part_id,
                part_name=part_name,
                created_at=_utc_now(),
                builder=builder,  # type: ignore[arg-type]
                selected_element_ids=selected_element_ids,
                params=params,
                notes=notes,
                code_path=str(code_path.resolve()),
                part_step_path=str(sb.part_step_path.resolve()),
                part_glb_path=str(sb.part_glb_path.resolve()),
                assembly_step_path=str(assembly_path.resolve()) if assembly_path else None,
                volume_mm3=sb.volume_mm3,
                part_bbox=sb.part_bbox,
                interference=interference,
                previews=previews,
            )
            ws.save_revision(record)
            ws.write_json(rev_dir / "metadata.json", record.model_dump())

            artifacts = [
                {"kind": "part_step", "path": record.part_step_path},
                {"kind": "preview_svg", "path": previews.static_svg_path},
                {"kind": "interactive_3d_html", "path": previews.interactive_html_path},
            ]
            if previews.static_png_path:
                artifacts.append({"kind": "preview_png", "path": previews.static_png_path})
            if record.assembly_step_path:
                artifacts.append({"kind": "assembly_step", "path": record.assembly_step_path})

            return ok_response(
                f"已生成零件版本 {rev_id} ({part_name})，{interference.summary}",
                record.model_dump(),
                artifacts=artifacts,
                issues=(
                    [{"code": "INTERFERENCE_DETECTED", "severity": "warning", "message": interference.summary}]
                    if interference.has_interference
                    else []
                ),
            )

        def _build_part(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            ws = _resolve_ws(a, c)
            return _execute_build_common(
                ws,
                part_id=str(a.get("part_id", "part_main")),
                part_name=str(a.get("part_name", "配套结构件")),
                code=str(a["code"]),
                builder="custom_code",
                selected_element_ids=list(a.get("selected_element_ids") or []),
                params=dict(a.get("params") or {}),
                notes=str(a.get("notes", "")),
                timeout_seconds=int(a.get("timeout_seconds", 45)),
            )

        self._add(
            name="build_part",
            domain="5_part_build_and_iteration",
            description="第三步：在 AST 安全校验隔离沙箱中执行 AI 编写的 build123d 代码（须将最终 Shape/Compound 赋值给 result），自动导出零件 STEP、装配体 STEP、执行布尔干涉检查并生成双输出预览（多视角标注图 + 单文件离线 3D 交互 HTML）。",
            properties={
                **PID_PROP,
                "part_id": STR,
                "part_name": STR,
                "code": STR,
                "selected_element_ids": STR_LIST,
                "params": {"type": "object"},
                "notes": STR,
                "timeout_seconds": INT,
            },
            required=["project_id", "code"],
            handler=_build_part,
            keywords=["build", "part", "build123d", "建模", "零件", "部件", "修改"],
        )

        def _build_parametric_part(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.parametric import generate_parametric_template_code

            ws = _resolve_ws(a, c)
            spec = ParametricSpec.model_validate(a.get("params") or {})
            return _execute_build_common(
                ws,
                part_id=str(a.get("part_id", spec.part_type)),
                part_name=spec.part_name,
                code=generate_parametric_template_code(),
                builder="parametric_template",
                selected_element_ids=list(a.get("selected_element_ids") or []),
                params=spec.model_dump(),
                notes=spec.extra_notes,
                timeout_seconds=int(a.get("timeout_seconds", 45)),
            )

        self._add(
            name="build_parametric_part",
            domain="5_part_build_and_iteration",
            description="使用确定性工业参数化模板快速生成 L 型支架 / 过渡板 / 法兰套，并自动执行干涉检查与双输出预览。",
            properties={
                **PID_PROP,
                "part_id": STR,
                "selected_element_ids": STR_LIST,
                "params": {"type": "object"},
                "timeout_seconds": INT,
            },
            required=["project_id"],
            handler=_build_parametric_part,
            keywords=["parametric", "bracket", "flange", "模板", "支架", "过渡板"],
        )

        self._add(
            name="list_revisions",
            domain="5_part_build_and_iteration",
            description="列出工程中全部已生成的零件/部件版本历史及其尺寸、干涉状态与预览路径。",
            properties={**PID_PROP},
            required=["project_id"],
            handler=lambda a, c: ok_response(
                "零件版本历史",
                {
                    "active_revision": _resolve_ws(a, c).load_manifest().get("active_revision"),
                    "revisions": [r.model_dump() for r in _resolve_ws(a, c).list_revisions()],
                },
            ),
            keywords=["revisions", "versions", "版本列表", "历史"],
        )

        self._add(
            name="restore_revision",
            domain="5_part_build_and_iteration",
            description="将工程当前激活的零件版本回滚或切换到指定历史版本。",
            properties={**PID_PROP, "revision_id": STR},
            required=["project_id", "revision_id"],
            handler=lambda a, c: ok_response(
                f"已切换当前激活版本至 {a['revision_id']}",
                _resolve_ws(a, c).set_active_revision(a["revision_id"]).model_dump(),
            ),
            keywords=["restore", "rollback", "回滚", "切换版本"],
        )

        def _export_assembly(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.interference import export_assembly_step
            from talktostep.core.preview_gen import generate_dual_previews

            ws = _resolve_ws(a, c)
            rev_ids = list(a["revision_ids"])
            revs = [ws.get_revision(rid) for rid in rev_ids]
            name = str(a.get("assembly_name", "custom_assembly"))
            out_step = ws.deliveries_dir / f"{name}.step"
            include_orig = bool(a.get("include_original", True))
            export_assembly_step(
                ws.original_step_path() if include_orig else None,
                [(f"{r.part_id}_{r.revision_id}", Path(r.part_step_path)) for r in revs],
                out_step,
            )
            insp = ws.load_inspection()
            previews = generate_dual_previews(
                original_glb_path=ws.original_glb_path() if include_orig else None,
                part_glb_paths=[(f"{r.part_id}_{r.revision_id}", Path(r.part_glb_path)) for r in revs],
                elements=[*(insp.planes if insp else []), *(insp.holes if insp else [])],
                output_dir=ws.previews_dir,
                prefix=name,
                title=f"{ws.root.name} · 装配体 {name}",
                subtitle=f"包含 {len(revs)} 个生成部件",
            )
            return ok_response(
                f"已导出多部件装配体 {out_step.name}",
                {"assembly_step_path": str(out_step.resolve()), "revisions": rev_ids, "previews": previews.model_dump()},
                artifacts=[
                    {"kind": "assembly_step", "path": str(out_step.resolve())},
                    {"kind": "preview_svg", "path": previews.static_svg_path},
                    {"kind": "interactive_3d_html", "path": previews.interactive_html_path},
                ],
            )

        self._add(
            name="export_assembly",
            domain="5_part_build_and_iteration",
            description="将只读原模型与多个指定零件版本合并导出为完整多部件装配体 STEP 与双输出预览。",
            properties={
                **PID_PROP,
                "revision_ids": STR_LIST,
                "assembly_name": STR,
                "include_original": BOOL,
            },
            required=["project_id", "revision_ids"],
            handler=_export_assembly,
            keywords=["assembly", "装配体", "多部件"],
        )

        def _render_preview(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.preview_gen import generate_dual_previews

            ws = _resolve_ws(a, c)
            insp = ws.load_inspection()
            rev_id = a.get("revision_id")
            include_orig = bool(a.get("include_original", True))
            highlight_ids = list(a.get("highlight_element_ids") or [])
            part_glbs: list[tuple[str, Path]] = []
            prefix = "preview_custom"
            title = f"{ws.root.name} · 几何预览"
            interf = None
            if rev_id:
                rec = ws.get_revision(str(rev_id))
                part_glbs.append((rec.part_id, Path(rec.part_glb_path)))
                prefix = f"{rec.revision_id}_custom"
                title = f"{ws.root.name} · {rec.revision_id} ({rec.part_name})"
                interf = rec.interference.summary
            previews = generate_dual_previews(
                original_glb_path=ws.original_glb_path() if include_orig else None,
                part_glb_paths=part_glbs,
                elements=[*(insp.planes if insp else []), *(insp.holes if insp else [])],
                highlight_ids=highlight_ids,
                output_dir=ws.previews_dir,
                prefix=prefix,
                title=title,
                subtitle=f"高亮特征: {', '.join(highlight_ids) if highlight_ids else '无'}",
                interference_summary=interf,
            )
            return ok_response(
                "已重新生成双输出预览（静态多视角标注图 + 单文件离线 3D 交互 HTML）",
                previews.model_dump(),
                artifacts=[
                    {"kind": "preview_svg", "path": previews.static_svg_path},
                    *([{"kind": "preview_png", "path": previews.static_png_path}] if previews.static_png_path else []),
                    {"kind": "interactive_3d_html", "path": previews.interactive_html_path},
                ],
            )

        self._add(
            name="render_preview",
            domain="5_part_build_and_iteration",
            description="按需重新渲染双输出预览（支持高亮指定平面/孔 ID、切换是否叠加原模型）。",
            properties={
                **PID_PROP,
                "revision_id": STR,
                "include_original": BOOL,
                "highlight_element_ids": STR_LIST,
            },
            required=["project_id"],
            handler=_render_preview,
            keywords=["preview", "render", "html", "png", "svg", "预览图", "3D交互"],
        )

        # ---------------------------------------------------------------------
        # 6. Independent Geometry Verification & Audit (2)
        # ---------------------------------------------------------------------
        def _check_interference(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.interference import check_step_interference

            ws = _resolve_ws(a, c)
            rec = ws.get_revision(str(a["revision_id"]))
            if a.get("other_revision_id"):
                ref_path = Path(ws.get_revision(str(a["other_revision_id"])).part_step_path)
            else:
                orig = ws.original_step_path()
                if orig is None:
                    raise ValueError("工程未导入原模型，请传入 other_revision_id 进行两零件间干涉检查")
                ref_path = orig
            report = check_step_interference(
                ref_path,
                Path(rec.part_step_path),
                tolerance_mm3=float(a.get("tolerance_mm3", 1e-2)),
            )
            return ok_response(report.summary, report.model_dump())

        self._add(
            name="check_interference",
            domain="6_geometry_audit",
            description="执行真实 OCCT 布尔交集干涉检查（零件与原模型，或两个零件版本之间）。",
            properties={**PID_PROP, "revision_id": STR, "other_revision_id": STR, "tolerance_mm3": NUM},
            required=["project_id", "revision_id"],
            handler=_check_interference,
            keywords=["interference", "collision", "干涉检查", "碰撞"],
        )

        def _verify_part(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.interference import verify_part_geometry

            ws = _resolve_ws(a, c)
            rec = ws.get_revision(str(a["revision_id"]))
            res = verify_part_geometry(
                Path(rec.part_step_path),
                original_step_path=ws.original_step_path(),
                tolerance_mm3=float(a.get("tolerance_mm3", 1e-2)),
            )
            return ok_response(
                f"独立几何审查 ({rec.revision_id}): {'通过' if res['ok'] else '未通过'}",
                res,
            )

        self._add(
            name="verify_part",
            domain="6_geometry_audit",
            description="对指定零件版本执行独立几何审查门禁（G01 实体有效性、G02 包围盒、G03 布尔干涉）。",
            properties={**PID_PROP, "revision_id": STR, "tolerance_mm3": NUM},
            required=["project_id", "revision_id"],
            handler=_verify_part,
            keywords=["verify", "audit", "核验", "审查门禁"],
        )

        # ---------------------------------------------------------------------
        # 7. Step 4: Engineering Drawing & Delivery (2)
        # ---------------------------------------------------------------------
        def _generate_drawing(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            from talktostep.core.drawing_gen import generate_2d_drawing

            ws = _resolve_ws(a, c)
            rev_id = str(a.get("revision_id") or ws.load_manifest().get("active_revision") or "")
            if not rev_id:
                raise ValueError("请提供 revision_id 或先生成零件版本")
            rec = ws.get_revision(rev_id)
            paper_size = str(a.get("paper_size", "A4"))
            title = str(a.get("title") or rec.part_name)
            drawing_id = f"drw_{len(ws.list_drawings()) + 1:03d}_{rev_id}"
            out_dir = ws.drawings_dir / drawing_id
            bundle = generate_2d_drawing(
                Path(rec.part_step_path),
                output_dir=out_dir,
                title=title,
                paper_size=paper_size,  # type: ignore[arg-type]
            )
            record = DrawingRecord(
                drawing_id=drawing_id,
                revision_id=rev_id,
                title=title,
                paper_size=bundle.paper_size,
                scale_label=bundle.scale_label,
                created_at=_utc_now(),
                dxf_path=str(bundle.dxf_path.resolve()),
                svg_path=str(bundle.svg_path.resolve()),
                pdf_path=str(bundle.pdf_path.resolve()),
                png_path=str(bundle.png_path.resolve()) if bundle.png_path else None,
                dimensions_summary=bundle.dimensions_summary,
            )
            ws.save_drawing(record)
            artifacts = [
                {"kind": "drawing_dxf", "path": record.dxf_path},
                {"kind": "drawing_svg", "path": record.svg_path},
                {"kind": "drawing_pdf", "path": record.pdf_path},
            ]
            if record.png_path:
                artifacts.append({"kind": "drawing_png", "path": record.png_path})
            return ok_response(
                f"已生成 2D 工程图 {drawing_id}（{bundle.paper_size} · 比例 {bundle.scale_label}）",
                record.model_dump(),
                artifacts=artifacts,
            )

        self._add(
            name="generate_drawing",
            domain="7_drawing_and_delivery",
            description="第四步：基于 build123d HLR 投影与 ezdxf 生成 1:1 比例三视图+等轴测工程图，输出 DXF、SVG、PDF 与 PNG 预览。",
            properties={
                **PID_PROP,
                "revision_id": STR,
                "title": STR,
                "paper_size": {"type": "string", "enum": ["A4", "A3"]},
            },
            required=["project_id"],
            handler=_generate_drawing,
            keywords=["drawing", "dxf", "pdf", "svg", "工程图", "三视图", "出图"],
        )

        def _export_delivery_bundle(a: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
            ws = _resolve_ws(a, c)
            rev_id = str(a.get("revision_id") or ws.load_manifest().get("active_revision") or "")
            if not rev_id:
                raise ValueError("请提供 revision_id 或先生成零件版本")
            out_zip = ws.deliveries_dir / f"{ws.root.name}_{rev_id}_bundle.zip"
            ws.package_delivery_zip(rev_id, out_zip)
            return ok_response(
                f"已打包最终交付包 {out_zip.name}",
                {"revision_id": rev_id, "bundle_zip_path": str(out_zip.resolve())},
                artifacts=[{"kind": "delivery_zip", "path": str(out_zip.resolve())}],
            )

        self._add(
            name="export_delivery_bundle",
            domain="7_drawing_and_delivery",
            description="将最终确认的零件 STEP、装配体 STEP、建模代码、双输出预览与 2D 工程图打包为可移交的 ZIP 交付包。",
            properties={**PID_PROP, "revision_id": STR},
            required=["project_id"],
            handler=_export_delivery_bundle,
            keywords=["export", "bundle", "zip", "交付包", "打包"],
        )
