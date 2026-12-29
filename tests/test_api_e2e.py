"""测试 FastAPI 端到端 5 阶段业务流、版本回退、打包下载、WebSocket 与错误边界。"""

from __future__ import annotations

import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.core.sample_parts import generate_nema17_motor_step
from backend.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        WORKSPACE_DIR=str(tmp_path / "workspace"),
        LLM_API_KEY="",
        ASR_ENABLED=False,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def test_full_end_to_end_workflow(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 1. 健康检查
    health = client.get("/api/health")
    assert health.status_code == 200
    health_data = health.json()
    assert health_data["coordinate_system"] == "CAD_Z_UP_MM"
    assert health_data["sandbox_mode"] == "persistent_worker"

    # 2. 上传 STEP 文件创建会话
    step_file = generate_nema17_motor_step(tmp_path / "upload_nema17.step")
    with step_file.open("rb") as fh:
        up = client.post(
            "/api/sessions/upload",
            files={"file": ("upload_nema17.step", fh, "application/octet-stream")},
        )
    assert up.status_code == 200, up.text
    sess = up.json()
    sid = sess["session_id"]
    assert len(sess["inspection"]["holes"]) == 4

    # 校验静态 GLB 可访问
    glb_resp = client.get(sess["glb_url"])
    assert glb_resp.status_code == 200
    assert glb_resp.content[:4] == b"glTF"

    # 3. 连接 WebSocket 进度通道
    with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
        hello = ws.receive_json()
        assert hello["stage"] == "connected"

    # 4. 选定前安装面与 4 个孔，请求解析工程参数 JSON
    front_plane = next(
        p
        for p in sess["inspection"]["planes"]
        if p["normal"][2] > 0.95 and abs(p["center"][2] - 40.0) < 0.5
    )
    selected_ids = [front_plane["id"], *[h["id"] for h in sess["inspection"]["holes"]]]
    plan_resp = client.post(
        f"/api/sessions/{sid}/plan",
        json={
            "prompt": "基于选中的4个孔，做一个8mm厚的L型安装支架，底板往-X延伸60mm，打2个M6腰型孔，拐角加5mm加强筋。",
            "selected_element_ids": selected_ids,
            "prefer_mode": "auto",
        },
    )
    assert plan_resp.status_code == 200, plan_resp.text
    plan_data = plan_resp.json()
    assert plan_data["mode_used"] == "parametric_template"
    assert plan_data["params"]["thickness_mm"] == 8.0
    assert plan_data["params"]["flange_extension_mm"] == 60.0

    # 5. 生成 v1 与修改板厚生成 v2
    gen_v1 = client.post(
        f"/api/sessions/{sid}/generate",
        json={
            "prompt": "v1 支架",
            "selected_element_ids": selected_ids,
            "params": plan_data["params"],
        },
    )
    assert gen_v1.status_code == 200, gen_v1.text
    v1 = gen_v1.json()
    assert v1["version_id"] == "v1"
    assert v1["interference"]["has_interference"] is False

    params_v2 = {**plan_data["params"], "thickness_mm": 10.0}
    gen_v2 = client.post(
        f"/api/sessions/{sid}/generate",
        json={
            "prompt": "v2 加厚支架",
            "selected_element_ids": selected_ids,
            "params": params_v2,
        },
    )
    assert gen_v2.status_code == 200, gen_v2.text
    assert gen_v2.json()["version_id"] == "v2"

    # 6. 验证历史版本列表与回退至 v1
    hist = client.get(f"/api/sessions/{sid}/versions").json()
    assert hist["active_version_id"] == "v2"
    assert len(hist["versions"]) == 2

    rb = client.post(f"/api/sessions/{sid}/versions/v1/rollback")
    assert rb.status_code == 200
    assert rb.json()["version_id"] == "v1"
    hist_after = client.get(f"/api/sessions/{sid}/versions").json()
    assert hist_after["active_version_id"] == "v1"

    # 7. 导出 2D 工程图与 ZIP 交付包
    draw_resp = client.post(
        f"/api/sessions/{sid}/versions/v1/drawing",
        json={"paper_size": "A4", "title": "NEMA17_Bracket_v1"},
    )
    assert draw_resp.status_code == 200, draw_resp.text
    draw_data = draw_resp.json()
    assert "<svg" in draw_data["svg_content"]

    zip_resp = client.get(draw_data["bundle_zip_url"])
    assert zip_resp.status_code == 200
    zip_file = tmp_path / "downloaded.zip"
    zip_file.write_bytes(zip_resp.content)
    with zipfile.ZipFile(zip_file, "r") as zf:
        names = set(zf.namelist())
        assert {
            "part.step",
            "assembly.step",
            "drawing.dxf",
            "drawing.svg",
            "drawing.pdf",
            "script.py",
            "params.json",
        }.issubset(names)


def test_error_boundaries(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 非法扩展名上传拦截
    bad_up = client.post(
        "/api/sessions/upload",
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_up.status_code == 400

    # 未开启 ASR 时返回明确 503
    asr_resp = client.post(
        "/api/asr/transcribe",
        files={"file": ("voice.webm", b"fake-audio", "audio/webm")},
    )
    assert asr_resp.status_code == 503

    # 未配置 Key 强制选择 LLM 模式应明确报错而非伪造结果
    sample = client.post("/api/sessions/sample?name=nema17_motor").json()
    bad_llm = client.post(
        f"/api/sessions/{sample['session_id']}/plan",
        json={"prompt": "做一个支架", "selected_element_ids": [], "prefer_mode": "llm"},
    )
    assert bad_llm.status_code == 400


def test_single_process_serves_built_frontend(tmp_path: Path) -> None:
    """验证当存在前端构建目录时，FastAPI 单进程同时服务根路径前端页面与 /api 接口。"""
    fake_dist = tmp_path / "frontend_dist"
    fake_dist.mkdir(parents=True)
    (fake_dist / "index.html").write_text("<!doctype html><title>TalkToSTEP-SPA</title>", encoding="utf-8")

    settings = Settings(WORKSPACE_DIR=str(tmp_path / "ws"), LLM_API_KEY="", ASR_ENABLED=False)
    app = create_app(
        settings=settings,
        frontend_dist_dir=fake_dist,
        warmup_sandbox_on_startup=False,
    )
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["frontend_bundled"] is True

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "TalkToSTEP-SPA" in root_resp.text
