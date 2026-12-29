"""Local per-project Git + Git LFS manager. Never discovers or mutates the enclosing TalkToSTEP repo."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any

from talktostep import __version__

IGNORE = """# TalkToSTEP local private workspace
/.talktostep/cache/
__pycache__/
*.py[cod]
.venv/
*.log
*.tmp
~$*
.env*
*.pem
*.key
*.pfx
*.p12
credentials.*
secrets.*
id_rsa*
id_ed25519*
"""

ATTR = "* -text\n" + "".join(
    f"*.{ext} filter=lfs diff=lfs merge=lfs -text\n"
    for ext in ("step", "stp", "iges", "igs", "glb", "dxf", "pdf", "png", "html", "zip")
)


def git(root: Path, *args: str, optional: bool = False) -> str:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-C", str(root), *args],
        check=False,
        env=env,
        capture_output=True,
        encoding="utf8",
        errors="replace",
    )
    if result.returncode:
        if optional:
            return ""
        raise ValueError(result.stderr.strip() or "Git 操作失败")
    return result.stdout.rstrip("\n")


def tool_version_lock() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    commit = None
    dirty = None
    if (root / ".git").exists():
        commit = git(root, "rev-parse", "HEAD", optional=True) or None
        dirty = bool(
            git(root, "status", "--porcelain", "--", "talktostep", "pyproject.toml", optional=True)
        )
    h = hashlib.sha256()
    pkg_dir = root / "talktostep"
    if pkg_dir.is_dir():
        for p in sorted(pkg_dir.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                h.update(p.relative_to(root).as_posix().encode() + b"\0")
                h.update(hashlib.sha256(p.read_bytes()).digest())
    installed = {d.name.lower() for d in metadata.distributions() if d.name}
    return {
        "tool": "TalkToSTEP",
        "version": __version__,
        "commit": commit,
        "dirty": dirty,
        "package_sha256": h.hexdigest(),
        "python": sys.version.split()[0],
        "dependencies": {
            p: metadata.version(p)
            for p in ("build123d", "ezdxf", "trimesh", "reportlab", "pydantic", "PyYAML", "jsonschema", "mcp")
            if p.lower() in installed
        },
        "schema_version": "1.0",
    }


def resolve_revision(root: Path, ref: str) -> str:
    if not re.fullmatch(r"[\w][\w.-]*", ref):
        raise ValueError("仅允许提交号或简单标签")
    return git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def _has_git_lfs(root: Path) -> bool:
    return bool(git(root, "lfs", "version", optional=True))


def restore_project(root: Path, target: Path, sha: str) -> dict[str, Any]:
    if target.exists() or target.parent != root.parent:
        raise ValueError("恢复必须使用新的同级工程编号")
    use_lfs = _has_git_lfs(root)
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".restore-") as tmp:
        dest = Path(tmp) / "copy"
        git(
            root,
            "clone",
            "--local",
            "--no-hardlinks",
            "--no-checkout",
            "--",
            str(root),
            str(dest),
        )
        git(dest, "remote", "remove", "origin")
        if use_lfs:
            git(dest, "lfs", "install", "--local")
            objects = root / ".git/lfs/objects"
            if objects.exists():
                shutil.copytree(objects, dest / ".git/lfs/objects", dirs_exist_ok=True)
        git(dest, "switch", "-C", "main", sha)
        if use_lfs:
            git(dest, "lfs", "fsck")
        if not (dest / "talktostep.yml").is_file() or git(dest, "status", "--porcelain"):
            raise ValueError("工程恢复不完整")
        dest.rename(target)
    return {"project_id": target.name, "head": sha}


def execute_git_action(ws: Any, action: str, args: dict[str, Any], target: Path | None = None) -> dict[str, Any]:
    root = Path(ws.root).resolve()
    repo = root / ".git"
    tool_repo_root = Path(__file__).resolve().parents[2]
    if not ws.manifest_path.is_file() or root == tool_repo_root:
        raise ValueError("只能管理 workspaces/ 下的独立 TalkToSTEP 工程，禁止操作主工具仓库")

    for path in (repo, root / ".gitignore", root / ".gitattributes", root / "talktostep.lock.json"):
        if path.exists() and path.resolve() != path:
            raise ValueError("版本管理文件不能使用符号链接")

    use_lfs = _has_git_lfs(root)
    if action == "init" and not repo.exists():
        if any((root / name).exists() for name in (".gitignore", ".gitattributes")):
            raise ValueError("工程目录已存在 Git 规则，需先核对，禁止覆盖")
        git(root, "init", "-b", "main")
        (root / ".gitignore").write_text(IGNORE, encoding="utf8")
        if use_lfs:
            (root / ".gitattributes").write_text(ATTR, encoding="utf8")
            git(root, "lfs", "install", "--local")
        else:
            (root / ".gitattributes").write_text("* -text\n", encoding="utf8")

    if not repo.is_dir() or Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("未找到独立工程 Git 仓库，请先调用 project_init")

    head = git(root, "rev-parse", "--verify", "HEAD", optional=True) or None
    if action in ("init", "status"):
        return {
            "head": head,
            "git_lfs_enabled": use_lfs,
            "changes": git(root, "status", "--porcelain", "-uall").splitlines(),
            "tags": git(root, "tag", "--list").splitlines(),
        }
    if action == "history":
        return {
            "history": git(root, "log", "-50", "--format=%H %cI %D %s").splitlines() if head else []
        }
    if action == "diff":
        refs = [resolve_revision(root, args[k]) for k in ("before", "after")]
        return {
            "files": git(root, "diff", "--name-status", *refs, "--").splitlines(),
            "config": git(
                root,
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                *refs,
                "--",
                "talktostep.yml",
                "design.json",
                "talktostep.lock.json",
                ".talktostep",
            )[:32000],
        }
    if action == "restore":
        assert target is not None
        return restore_project(root, target, resolve_revision(root, args["ref"]))

    if "base_head" in args and args["base_head"] != head:
        raise ValueError("工程 HEAD 已变化，请重新查询 project_status")

    if action == "tag":
        if not head or git(root, "status", "--porcelain"):
            raise ValueError("请先提交工程修改后再打标签")
        git(root, "tag", "--", args["tag"], head)
        return {"head": head, "tag": args["tag"]}

    if action != "commit" or not str(args.get("message", "")).strip():
        raise ValueError("需要非空的提交说明 message")

    if git(root, "diff", "--cached", "--name-only"):
        raise ValueError("已有暂存内容，请先处理")

    ws.write_json(root / "talktostep.lock.json", tool_version_lock())
    try:
        git(root, "add", "-A", "--", ".")
        git(root, "commit", "-m", str(args["message"]).strip())
    except ValueError:
        git(root, "reset", "--", ".")
        raise
    return {"head": resolve_revision(root, "HEAD")}
