"""标准 stdio JSON-RPC 2.0 MCP Server 协议握手、工具列表与调用测试。"""

from __future__ import annotations

import json
from pathlib import Path

from talktostep.runtime.mcp_server import create_mcp_server


def test_mcp_server_protocol_and_tools(tmp_path: Path) -> None:
    server = create_mcp_server(tmp_path / "workspaces")
    assert server.name == "talktostep"

    init_resp = server.handle_request(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "talktostep"
    assert init_resp["result"]["protocolVersion"] == "2025-06-18"

    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert list_resp is not None
    tools = list_resp["result"]["tools"]
    assert len(tools) == 34

    call_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_projects", "arguments": {}},
        }
    )
    assert call_resp is not None
    assert call_resp["result"]["isError"] is False
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["status"] == "ok"
    assert payload["data"]["projects"] == []
