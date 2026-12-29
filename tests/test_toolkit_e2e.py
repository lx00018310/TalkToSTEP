"""TalkToSTEP 纯工具集端到端测试：CLI、34 工具契约、工作区隔离、本地 Git 生命周期与四步建模闭环。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from talktostep.cli import main as cli_main
from talktostep.core.sandbox import SandboxSecurityError, validate_code_safety
from talktostep.core.workspace import ProjectManager
from talktostep.runtime.tools import ToolCatalog

HAS_BUILD123D = importlib.util.find_spec("build123d") is not None


def test_tool_catalog_registers_all_34_tools_and_discovery() -> None:
    catalog = ToolCatalog()
    listed = catalog.list_tools_grouped()
    assert listed["status"] == "ok"
    assert listed["data"]["total"] == 34
    assert len(listed["data"]["domains"]) == 7

    found = catalog.call_tool("find_tools", {"query": "工程图"})
    assert found["status"] == "ok"
    names = {item["name"] for item in found["data"]["tools"]}
    assert "generate_drawing" in names

    desc = catalog.call_tool("describe_tool", {"tool_id": "build_part"})
    assert desc["status"] == "ok"
    assert "code" in desc["data"]["inputSchema"]["required"]


def test_sandbox_ast_blocks_dangerous_code() -> None:
    for bad_code in (
        "import os\nresult = None",
        "import subprocess\nresult = None",
        "open('secret.txt')\nresult = None",
        "eval('1+1')\nresult = None",
        "x = ().__class__.__bases__\nresult = None",
    ):
        with pytest.raises(SandboxSecurityError):
            validate_code_safety(bad_code)


def test_workspace_ledger_and_local_project_git_lifecycle(tmp_path: Path) -> None:
    catalog = ToolCatalog()
    pm = ProjectManager(tmp_path / "workspaces")
    ctx = {"pm": pm}

    # 1. 创建隔离私有工程（自动初始化本地独立 Git 仓库）
    created = catalog.call_tool(
        "create_project",
        {"project_id": "demo_bracket", "name": "电机支架工程", "description": "私有工程测试"},
        ctx,
    )
    assert created["status"] == "ok"
    proj_root = tmp_path / "workspaces" / "demo_bracket"
    assert (proj_root / ".git").is_dir()
    assert (proj_root / "talktostep.yml").is_file()

    # 2. 第二步账本：需求、问题、设计草案与确认
    req = catalog.call_tool(
        "upsert_requirement",
        {
            "project_id": "demo_bracket",
            "summary": "在电机前安装面做一个 8mm 厚 L 型支架，底板留两个 M6 腰型孔",
            "source_type": "oral",
            "selected_element_ids": ["plane_001", "hole_001"],
        },
        ctx,
    )
    assert req["status"] == "ok"

    q = catalog.call_tool(
        "add_question",
        {"project_id": "demo_bracket", "question": "底板延伸长度取 60mm 还是 80mm？", "target": "flange_extension_mm"},
        ctx,
    )
    assert q["status"] == "ok"
    qid = q["data"]["id"]

    resolved = catalog.call_tool(
        "resolve_question",
        {"project_id": "demo_bracket", "question_id": qid, "answer": "取 60mm"},
        ctx,
    )
    assert resolved["status"] == "ok"
    assert resolved["data"]["status"] == "resolved"

    draft = catalog.call_tool(
        "propose_design",
        {"project_id": "demo_bracket", "spec": {"thickness_mm": 8.0, "flange_extension_mm": 60.0}},
        ctx,
    )
    assert draft["status"] == "ok"
    rev = draft["data"]["revision"]

    confirmed = catalog.call_tool("confirm_design", {"project_id": "demo_bracket", "revision": rev}, ctx)
    assert confirmed["status"] == "ok"

    # 3. 工程内独立本地 Git 提交、历史、打标、对比与恢复
    c1 = catalog.call_tool("project_commit", {"project_id": "demo_bracket", "message": "init confirmed design"}, ctx)
    assert c1["status"] == "ok"
    head1 = c1["data"]["head"]
    assert head1

    tag_res = catalog.call_tool(
        "project_tag",
        {"project_id": "demo_bracket", "tag": "v1-design", "base_head": head1},
        ctx,
    )
    assert tag_res["status"] == "ok"

    # 再次变更并提交
    catalog.call_tool(
        "upsert_requirement",
        {"project_id": "demo_bracket", "summary": "增加 5mm 加强筋", "source_type": "sketch"},
        ctx,
    )
    c2 = catalog.call_tool(
        "project_commit",
        {"project_id": "demo_bracket", "message": "add rib requirement", "base_head": head1},
        ctx,
    )
    assert c2["status"] == "ok"
    head2 = c2["data"]["head"]

    hist = catalog.call_tool("project_history", {"project_id": "demo_bracket"}, ctx)
    assert hist["status"] == "ok"
    assert len(hist["data"]["history"]) == 2

    diff = catalog.call_tool("project_diff", {"project_id": "demo_bracket", "before": head1, "after": head2}, ctx)
    assert diff["status"] == "ok"
    assert diff["data"]["files"]

    restored = catalog.call_tool(
        "project_restore",
        {"project_id": "demo_bracket", "ref": "v1-design", "new_project_id": "demo_bracket_v1"},
        ctx,
    )
    assert restored["status"] == "ok"
    assert (tmp_path / "workspaces" / "demo_bracket_v1" / "talktostep.yml").is_file()


def test_cli_doctor_and_tool_list(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["tool", "list"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert out["data"]["total"] == 34

    rc2 = cli_main(["doctor"])
    assert rc2 == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["status"] == "ok"
    assert doc["data"]["tool"] == "TalkToSTEP"


@pytest.mark.skipif(not HAS_BUILD123D, reason="需要安装 build123d (Python 3.11 .venv)")
def test_full_four_step_cad_workflow_e2e(tmp_path: Path) -> None:
    catalog = ToolCatalog()
    pm = ProjectManager(tmp_path / "workspaces")
    ctx = {"pm": pm}

    # Step 1: 创建工程并导入内置 NEMA17 电机样例
    assert catalog.call_tool("create_project", {"project_id": "motor_e2e"}, ctx)["status"] == "ok"
    imp = catalog.call_tool("load_sample_model", {"project_id": "motor_e2e", "sample_name": "nema17"}, ctx)
    assert imp["status"] == "ok"
    assert imp["data"]["plane_count"] >= 4
    assert imp["data"]["hole_count"] == 4
    assert Path(imp["data"]["previews"]["static_svg_path"]).is_file()
    assert Path(imp["data"]["previews"]["interactive_html_path"]).is_file()

    # Step 1 测量两个安装孔间距（标准 NEMA17 为 31mm 或 31*sqrt(2)）
    holes = imp["data"]["holes"]
    meas = catalog.call_tool(
        "measure_geometry",
        {"project_id": "motor_e2e", "element_a": holes[0]["id"], "element_b": holes[1]["id"]},
        ctx,
    )
    assert meas["status"] == "ok"
    assert meas["data"]["hole_pitch_mm"] in (pytest.approx(31.0, abs=0.2), pytest.approx(43.84, abs=0.3))

    # Step 3: 生成参数化 L 型支架 + 双输出预览 + 独立核验
    front_plane = max(
        (p for p in imp["data"]["top_planes"] if abs(p["normal"][2] - 1.0) < 0.05 and abs(p["center"][2] - 40.0) < 0.5),
        key=lambda item: item["area"],
    )
    sel_ids = [front_plane["id"], *[h["id"] for h in holes[:4]]]
    built = catalog.call_tool(
        "build_parametric_part",
        {
            "project_id": "motor_e2e",
            "selected_element_ids": sel_ids,
            "params": {"part_name": "42电机L型支架", "part_type": "l_bracket", "thickness_mm": 8.0},
        },
        ctx,
    )
    assert built["status"] == "ok"
    rev_id = built["data"]["revision_id"]
    assert built["data"]["interference"]["has_interference"] is False
    assert Path(built["data"]["previews"]["interactive_html_path"]).is_file()

    ver = catalog.call_tool("verify_part", {"project_id": "motor_e2e", "revision_id": rev_id}, ctx)
    assert ver["status"] == "ok"
    assert ver["data"]["ok"] is True

    # Step 4: 生成 2D 工程图与最终交付包
    drw = catalog.call_tool("generate_drawing", {"project_id": "motor_e2e", "revision_id": rev_id}, ctx)
    assert drw["status"] == "ok"
    assert Path(drw["data"]["dxf_path"]).is_file()
    assert Path(drw["data"]["svg_path"]).is_file()
    assert Path(drw["data"]["pdf_path"]).is_file()

    bundle = catalog.call_tool("export_delivery_bundle", {"project_id": "motor_e2e", "revision_id": rev_id}, ctx)
    assert bundle["status"] == "ok"
    assert Path(bundle["data"]["bundle_zip_path"]).is_file()
