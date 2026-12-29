"""TalkToSTEP 标准 stdio JSON-RPC 2.0 MCP Server（零外部 SDK 版本漂移，暴露全部 34 个工具）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from talktostep import __version__
from talktostep.core.workspace import ProjectManager, ProjectWorkspace
from talktostep.runtime.tools import ToolCatalog

SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


class StdioMcpServer:
    """面向 AI Agent 的标准 stdio MCP 服务实例。"""

    def __init__(self, target_dir: Path) -> None:
        self.name = "talktostep"
        self.version = __version__
        self.resolved_dir = Path(target_dir).expanduser().resolve()
        self.catalog = ToolCatalog()
        if (self.resolved_dir / "talktostep.yml").is_file():
            self.ctx: dict[str, Any] = {
                "ws": ProjectWorkspace(self.resolved_dir),
                "pm": ProjectManager(self.resolved_dir.parent),
            }
        else:
            self.ctx = {"pm": ProjectManager(self.resolved_dir)}

    def all_mcp_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": d["name"],
                "description": d["description"],
                "inputSchema": d["inputSchema"],
            }
            for d in self.catalog.all_descriptors()
        ]

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        if "id" not in req:
            return None
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": req["id"]}
        method = req.get("method")
        params = req.get("params") or {}

        if method == "initialize":
            req_ver = params.get("protocolVersion")
            proto_ver = req_ver if req_ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[-1]
            reply["result"] = {
                "protocolVersion": proto_ver,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": self.name, "version": self.version},
            }
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": self.all_mcp_tools()}
        elif method == "tools/call":
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            res = self.catalog.call_tool(tool_name, arguments, self.ctx)
            is_error = res.get("status") != "ok"
            reply["result"] = {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "isError": is_error,
            }
        else:
            reply["error"] = {"code": -32601, "message": f"Method not found: {method}"}
        return reply

    def serve_stdio(self) -> None:
        sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
                sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue
            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()


def create_mcp_server(target_dir: Path) -> StdioMcpServer:
    return StdioMcpServer(target_dir)


def serve_stdio(target_dir: Path) -> None:
    create_mcp_server(target_dir).serve_stdio()
