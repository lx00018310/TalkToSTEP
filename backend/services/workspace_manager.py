"""会话工作区管理：只读原模型隔离、元数据持久化与导出打包。"""

from __future__ import annotations

import json
import re
import uuid
import zipfile
from pathlib import Path

from backend.core.history import VersionHistoryStore
from backend.models import StepInspectionResult

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")
ALLOWED_CAD_SUFFIXES = {".step", ".stp", ".iges", ".igs"}


class SessionWorkspace:
    """单个会话目录的封装对象，确保原模型只读隔离。"""

    def __init__(self, session_id: str, session_dir: Path) -> None:
        self.session_id = session_id
        self.session_dir = session_dir
        self.original_dir = session_dir / "original"
        self.history = VersionHistoryStore(session_dir)

    @property
    def metadata_path(self) -> Path:
        return self.session_dir / "session.json"

    @property
    def original_glb_path(self) -> Path:
        return self.original_dir / "model.glb"

    def save_metadata(self, original_step_path: Path, inspection: StepInspectionResult) -> None:
        """持久化会话原模型路径与拓扑解析结果。"""
        payload = {
            "session_id": self.session_id,
            "original_step_path": str(original_step_path.resolve()),
            "inspection": inspection.model_dump(),
        }
        tmp_path = self.metadata_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(self.metadata_path)

    def load_metadata(self) -> tuple[Path, StepInspectionResult]:
        """读取会话原模型路径与拓扑解析结果。"""
        if not self.metadata_path.exists():
            raise FileNotFoundError(f"会话不存在或尚未初始化: {self.session_id}")
        data = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        return Path(data["original_step_path"]), StepInspectionResult.model_validate(
            data["inspection"]
        )


class WorkspaceManager:
    """统一管理 workspace/ 下的所有本地建模会话。"""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        name = Path(filename).name
        cleaned = SAFE_FILENAME_RE.sub("_", name).strip("._")
        return cleaned or "model.step"

    def create_session(self) -> SessionWorkspace:
        """创建全新独立会话目录。"""
        session_id = uuid.uuid4().hex[:12]
        session_dir = self.workspace_root / session_id
        (session_dir / "original").mkdir(parents=True, exist_ok=True)
        (session_dir / "versions").mkdir(parents=True, exist_ok=True)
        return SessionWorkspace(session_id=session_id, session_dir=session_dir)

    def get_session(self, session_id: str) -> SessionWorkspace:
        """按 session_id 获取已有会话，防止路径穿越。"""
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", session_id):
            raise ValueError(f"非法 session_id: {session_id}")
        session_dir = (self.workspace_root / session_id).resolve()
        if session_dir.parent != self.workspace_root or not session_dir.exists():
            raise FileNotFoundError(f"未找到会话: {session_id}")
        return SessionWorkspace(session_id=session_id, session_dir=session_dir)

    def to_file_url(self, file_path: Path) -> str:
        """将工作区内的物理路径转换为静态访问 URL（/files/...）。"""
        resolved = file_path.resolve()
        rel = resolved.relative_to(self.workspace_root)
        return "/files/" + rel.as_posix()

    @staticmethod
    def build_export_bundle_zip(zip_path: Path, files: dict[str, Path]) -> Path:
        """将 3D STEP 与 2D 图纸打包为单个可下载 ZIP。"""
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, src in files.items():
                if src.exists():
                    zf.write(src, arcname=arcname)
        return zip_path
