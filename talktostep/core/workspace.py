"""隔离工程工作区管理器（workspaces/<project_id>/），原模型只读、版本可追溯、与公开工具仓彻底分离。"""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import yaml

from talktostep.models import DrawingRecord, PartRevisionRecord, StepInspectionResult


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _safe_project_id(project_id: str) -> str:
    cleaned = project_id.strip()
    if not cleaned or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", cleaned):
        raise ValueError("project_id 仅允许字母、数字、点、下划线和连字符，且不能以符号开头")
    return cleaned


class ProjectWorkspace:
    """管理单个工程目录 workspaces/<project_id>/ 内的所有只读输入、账本、零件版本、预览与工程图。"""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.manifest_path = self.root / "talktostep.yml"
        self.design_path = self.root / "design.json"
        self.original_dir = self.root / "original"
        self.parts_dir = self.root / "parts"
        self.previews_dir = self.root / "previews"
        self.drawings_dir = self.root / "drawings"
        self.deliveries_dir = self.root / "deliveries"
        self.meta_dir = self.root / ".talktostep"

    def ensure_dirs(self) -> None:
        for d in (
            self.root,
            self.original_dir,
            self.parts_dir,
            self.previews_dir,
            self.drawings_dir,
            self.deliveries_dir,
            self.meta_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def read_json(self, path: Path, default: Any = None) -> Any:
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.is_file():
            return {
                "project_id": self.root.name,
                "name": self.root.name,
                "created_at": _utc_now(),
                "coordinate_system": "CAD_Z_UP_MM",
                "original_model": None,
                "active_revision": None,
                "confirmed_design_revision": None,
            }
        return yaml.safe_load(self.manifest_path.read_text(encoding="utf-8")) or {}

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        self.ensure_dirs()
        self.manifest_path.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    # ---------- 只读原模型 ----------
    def original_step_path(self) -> Path | None:
        manifest = self.load_manifest()
        rel = manifest.get("original_model")
        if not rel:
            return None
        path = self.root / rel
        return path if path.is_file() else None

    def original_glb_path(self) -> Path | None:
        p = self.original_dir / "original.glb"
        return p if p.is_file() else None

    def load_inspection(self) -> StepInspectionResult | None:
        data = self.read_json(self.original_dir / "inspection.json")
        return StepInspectionResult.model_validate(data) if data else None

    def save_inspection(self, inspection: StepInspectionResult) -> None:
        self.write_json(self.original_dir / "inspection.json", inspection.model_dump())

    # ---------- 需求与待确认问题账本 ----------
    def list_requirements(self) -> list[dict[str, Any]]:
        return list(self.read_json(self.meta_dir / "requirements.json", default=[]))

    def upsert_requirement(self, req: dict[str, Any]) -> dict[str, Any]:
        items = self.list_requirements()
        req_id = str(req.get("id") or f"req_{len(items) + 1:03d}")
        entry = {
            "id": req_id,
            "summary": str(req["summary"]).strip(),
            "source_type": str(req.get("source_type", "oral")),  # oral / sketch / annotation / doc
            "selected_element_ids": list(req.get("selected_element_ids") or []),
            "attachments": list(req.get("attachments") or []),
            "status": str(req.get("status", "active")),
            "updated_at": _utc_now(),
        }
        updated = False
        for i, existing in enumerate(items):
            if existing.get("id") == req_id:
                items[i] = entry
                updated = True
                break
        if not updated:
            items.append(entry)
        self.write_json(self.meta_dir / "requirements.json", items)
        return entry

    def list_questions(self) -> list[dict[str, Any]]:
        return list(self.read_json(self.meta_dir / "questions.json", default=[]))

    def add_question(self, question: str, target: str = "", default_assumption: str = "") -> dict[str, Any]:
        items = self.list_questions()
        qid = f"q_{len(items) + 1:03d}"
        entry = {
            "id": qid,
            "question": question.strip(),
            "target": target.strip(),
            "default_assumption": default_assumption.strip(),
            "status": "open",
            "answer": None,
            "created_at": _utc_now(),
            "resolved_at": None,
        }
        items.append(entry)
        self.write_json(self.meta_dir / "questions.json", items)
        return entry

    def resolve_question(self, question_id: str, answer: str) -> dict[str, Any]:
        items = self.list_questions()
        for item in items:
            if item.get("id") == question_id:
                item["status"] = "resolved"
                item["answer"] = answer.strip()
                item["resolved_at"] = _utc_now()
                self.write_json(self.meta_dir / "questions.json", items)
                return item
        raise ValueError(f"未找到问题编号: {question_id}")

    # ---------- 设计草案与确认版本 ----------
    def load_design(self) -> dict[str, Any]:
        return self.read_json(
            self.design_path,
            default={"drafts": [], "confirmed_revision": None, "confirmed": None},
        )

    def propose_design(self, spec: dict[str, Any], note: str = "") -> dict[str, Any]:
        design = self.load_design()
        drafts = list(design.get("drafts") or [])
        rev_id = f"design_{len(drafts) + 1:03d}"
        draft = {
            "revision": rev_id,
            "created_at": _utc_now(),
            "note": note,
            "spec": spec,
            "status": "draft",
        }
        drafts.append(draft)
        design["drafts"] = drafts
        self.write_json(self.design_path, design)
        return draft

    def confirm_design(self, revision: str) -> dict[str, Any]:
        design = self.load_design()
        for draft in design.get("drafts") or []:
            if draft.get("revision") == revision:
                draft["status"] = "confirmed"
                draft["confirmed_at"] = _utc_now()
                design["confirmed_revision"] = revision
                design["confirmed"] = draft["spec"]
                self.write_json(self.design_path, design)
                manifest = self.load_manifest()
                manifest["confirmed_design_revision"] = revision
                self.save_manifest(manifest)
                return draft
        raise ValueError(f"未找到设计草案版本: {revision}")

    # ---------- 零件建模版本 ----------
    def list_revisions(self) -> list[PartRevisionRecord]:
        raw = self.read_json(self.meta_dir / "revisions.json", default=[])
        return [PartRevisionRecord.model_validate(item) for item in raw]

    def get_revision(self, revision_id: str) -> PartRevisionRecord:
        for rec in self.list_revisions():
            if rec.revision_id == revision_id:
                return rec
        raise ValueError(f"未找到零件版本: {revision_id}")

    def next_revision_id(self) -> str:
        existing = self.list_revisions()
        return f"rev_{len(existing) + 1:03d}"

    def save_revision(self, record: PartRevisionRecord) -> PartRevisionRecord:
        records = [r.model_dump() for r in self.list_revisions()]
        records.append(record.model_dump())
        self.write_json(self.meta_dir / "revisions.json", records)
        manifest = self.load_manifest()
        manifest["active_revision"] = record.revision_id
        self.save_manifest(manifest)
        return record

    def set_active_revision(self, revision_id: str) -> PartRevisionRecord:
        rec = self.get_revision(revision_id)
        manifest = self.load_manifest()
        manifest["active_revision"] = rec.revision_id
        self.save_manifest(manifest)
        return rec

    # ---------- 工程图记录 ----------
    def list_drawings(self) -> list[DrawingRecord]:
        raw = self.read_json(self.meta_dir / "drawings.json", default=[])
        return [DrawingRecord.model_validate(item) for item in raw]

    def save_drawing(self, record: DrawingRecord) -> DrawingRecord:
        records = [r.model_dump() for r in self.list_drawings()]
        records.append(record.model_dump())
        self.write_json(self.meta_dir / "drawings.json", records)
        return record

    def package_delivery_zip(self, revision_id: str, output_zip: Path) -> Path:
        rec = self.get_revision(revision_id)
        drawings = [d for d in self.list_drawings() if d.revision_id == revision_id]
        output_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for label, fp in (
                ("part.step", rec.part_step_path),
                ("assembly.step", rec.assembly_step_path),
                ("code.py", rec.code_path),
            ):
                if fp and Path(fp).is_file():
                    zf.write(fp, arcname=f"{revision_id}/{label}")
            if rec.previews:
                for label, fp in (
                    ("preview.svg", rec.previews.static_svg_path),
                    ("preview.png", rec.previews.static_png_path),
                    ("viewer_3d.html", rec.previews.interactive_html_path),
                ):
                    if fp and Path(fp).is_file():
                        zf.write(fp, arcname=f"{revision_id}/previews/{label}")
            if drawings:
                latest = drawings[-1]
                for label, fp in (
                    ("drawing.dxf", latest.dxf_path),
                    ("drawing.svg", latest.svg_path),
                    ("drawing.pdf", latest.pdf_path),
                    ("drawing.png", latest.png_path),
                ):
                    if fp and Path(fp).is_file():
                        zf.write(fp, arcname=f"{revision_id}/drawing/{label}")
        return output_zip


class ProjectManager:
    """管理 workspaces/ 根目录下的所有独立工程。"""

    def __init__(self, workspace_root: Path) -> None:
        self.root = Path(workspace_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def list_projects(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for child in sorted(self.root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            ws = ProjectWorkspace(child)
            if not ws.manifest_path.is_file():
                continue
            m = ws.load_manifest()
            results.append(
                {
                    "project_id": child.name,
                    "name": m.get("name", child.name),
                    "created_at": m.get("created_at"),
                    "original_model": m.get("original_model"),
                    "active_revision": m.get("active_revision"),
                    "has_local_git": (child / ".git").is_dir(),
                }
            )
        return results

    def create_project(self, project_id: str, name: str | None = None, description: str = "") -> ProjectWorkspace:
        pid = _safe_project_id(project_id)
        target = self.root / pid
        if (target / "talktostep.yml").is_file():
            raise ValueError(f"工程已存在: {pid}")
        ws = ProjectWorkspace(target)
        ws.ensure_dirs()
        ws.save_manifest(
            {
                "project_id": pid,
                "name": (name or pid).strip(),
                "description": description.strip(),
                "created_at": _utc_now(),
                "coordinate_system": "CAD_Z_UP_MM",
                "original_model": None,
                "active_revision": None,
                "confirmed_design_revision": None,
            }
        )
        return ws

    def get_workspace(self, project_id: str) -> ProjectWorkspace:
        pid = _safe_project_id(project_id)
        target = self.root / pid
        ws = ProjectWorkspace(target)
        if not ws.manifest_path.is_file():
            raise ValueError(f"工程不存在: {pid}（请先调用 create_project）")
        return ws

    def copy_into_original(self, ws: ProjectWorkspace, source_file: Path) -> Path:
        src = Path(source_file).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"源文件不存在: {src}")
        suffix = src.suffix.lower()
        if suffix not in {".step", ".stp", ".iges", ".igs"}:
            raise ValueError(f"不支持的三维中间格式: {suffix}（仅支持 .step/.stp/.iges/.igs）")
        ws.ensure_dirs()
        dest = ws.original_dir / src.name
        if dest.resolve() != src:
            shutil.copy2(src, dest)
        manifest = ws.load_manifest()
        manifest["original_model"] = f"original/{src.name}"
        ws.save_manifest(manifest)
        return dest
