"""TalkToSTEP Command-Line Interface for AI Agents (CLI + stdio MCP)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from talktostep.core.workspace import ProjectManager, ProjectWorkspace
from talktostep.runtime.tools import ToolCatalog


def default_workspace_dir() -> Path:
    """Resolve default workspace root: TALKTOSTEP_WORKSPACE_DIR > repo workspaces/ > cwd/workspaces."""
    env_dir = os.environ.get("TALKTOSTEP_WORKSPACE_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    pkg_root = Path(__file__).resolve().parents[1]
    if (pkg_root / "pyproject.toml").is_file() and (pkg_root / "talktostep").is_dir():
        return (pkg_root / "workspaces").resolve()
    return (Path.cwd() / "workspaces").resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="talktostep",
        description="TalkToSTEP — 面向 AI Agent 的本地 STEP/IGES 建模与工程图工具集（主入口：doctor / tool / mcp）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="检查 Python、build123d/OCCT、ezdxf、Pillow、Git 与 Git LFS 就绪状态")

    p_tool = sub.add_parser("tool", help="列出、检索、查看契约或调用全部 TalkToSTEP 统一工具")
    p_tool.add_argument("action", choices=["list", "find", "describe", "call"])
    p_tool.add_argument("target", nargs="?", default="")
    p_tool.add_argument("--dir", default=None, help="工作区或单工程目录（默认指向仓内 workspaces/）")
    p_tool.add_argument("--args", default="{}", help="JSON 格式工具入参")

    p_mcp = sub.add_parser("mcp", help="启动面向 AI Agent 的标准 stdio MCP 服务")
    p_mcp.add_argument("--dir", default=None, help="工作区或单工程目录（默认指向仓内 workspaces/）")

    args = parser.parse_args(argv)
    catalog = ToolCatalog()

    if args.cmd == "doctor":
        res = catalog.call_tool("check_environment", {})
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("status") == "ok" else 1

    if args.cmd == "tool":
        if args.action == "list":
            res = catalog.list_tools_grouped()
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.action == "find":
            res = catalog.call_tool("find_tools", {"query": args.target})
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("status") == "ok" else 1
        if args.action == "describe":
            res = catalog.call_tool("describe_tool", {"tool_id": args.target})
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("status") == "ok" else 1

        try:
            call_args = json.loads(args.args)
        except json.JSONDecodeError as exc:
            print(json.dumps({"status": "error", "summary": f"--args 不是合法 JSON: {exc}"}, ensure_ascii=False))
            return 1

        target_path = Path(args.dir).expanduser().resolve() if args.dir else default_workspace_dir()
        if (target_path / "talktostep.yml").is_file():
            ctx = {"ws": ProjectWorkspace(target_path), "pm": ProjectManager(target_path.parent)}
        else:
            ctx = {"pm": ProjectManager(target_path)}
        res = catalog.call_tool(args.target, call_args, ctx)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("status") == "ok" else 1

    if args.cmd == "mcp":
        from talktostep.runtime.mcp_server import serve_stdio

        target_path = Path(args.dir).expanduser().resolve() if args.dir else default_workspace_dir()
        serve_stdio(target_path)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
