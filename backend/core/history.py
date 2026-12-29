"""历史版本持久化与回退管理模块。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from backend.models import VersionRecord

VERSION_ID_RE = re.compile(r"^v[1-9]\d*$")


class VersionHistoryStore:
    """管理单个会话下每次生成的版本清单与当前激活版本，支持无损回退。"""

    def __init__(self, session_dir: Path) -> None:
        self._session_dir = session_dir
        self._versions_dir = session_dir / "versions"
        self._versions_dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self._versions_dir / "history.json"

    def _load_raw(self) -> dict:
        if not self._index_path.exists():
            return {"active_version_id": None, "versions": []}
        return json.loads(self._index_path.read_text(encoding="utf-8"))

    def _save_raw(self, payload: dict) -> None:
        tmp_path = self._index_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(self._index_path)

    def next_version_id(self) -> str:
        """分配递增版本号（v1, v2, ...）。"""
        data = self._load_raw()
        return f"v{len(data['versions']) + 1}"

    def version_dir(self, version_id: str) -> Path:
        """获取并创建指定版本的独立产物目录，校验版本号防止路径穿越。"""
        if not VERSION_ID_RE.fullmatch(version_id):
            raise ValueError(f"非法版本号: {version_id}")
        target = (self._versions_dir / version_id).resolve()
        if target.parent != self._versions_dir.resolve():
            raise ValueError(f"版本号路径越界: {version_id}")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def append_version(self, record: VersionRecord) -> VersionRecord:
        """追加新版本记录，并自动将其设为当前激活版本。"""
        data = self._load_raw()
        data["versions"].append(record.model_dump())
        data["active_version_id"] = record.version_id
        self._save_raw(data)

        # 同时在版本目录下保存独立脚本快照，便于直接查阅或导出
        vdir = self.version_dir(record.version_id)
        (vdir / "script.py").write_text(record.code, encoding="utf-8")
        (vdir / "params.json").write_text(
            json.dumps(record.params.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return record

    def list_versions(self) -> tuple[str | None, list[VersionRecord]]:
        """返回 (当前激活版本 ID, 按时间倒序排列的版本列表)。"""
        data = self._load_raw()
        records = [VersionRecord.model_validate(item) for item in data["versions"]]
        return data.get("active_version_id"), list(reversed(records))

    def get_version(self, version_id: str) -> VersionRecord | None:
        """按 version_id 查找版本快照。"""
        data = self._load_raw()
        for item in data["versions"]:
            if item.get("version_id") == version_id:
                return VersionRecord.model_validate(item)
        return None

    def rollback_to(self, version_id: str) -> VersionRecord:
        """回退当前激活版本指针至指定历史版本（不删除其他历史记录）。"""
        data = self._load_raw()
        target = None
        for item in data["versions"]:
            if item.get("version_id") == version_id:
                target = VersionRecord.model_validate(item)
                break
        if target is None:
            raise KeyError(f"未找到历史版本: {version_id}")
        data["active_version_id"] = version_id
        self._save_raw(data)
        return target
