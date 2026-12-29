"""TalkToSTEP FastAPI 后端主入口（REST API + WebSocket 进度推送 + 静态文件导出）。"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import tempfile
from collections import defaultdict
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.config import PROJECT_ROOT, Settings, get_settings
from backend.core.drawing_gen import generate_2d_drawing
from backend.core.interference import check_step_interference, export_assembly_step
from backend.core.sample_parts import generate_sample_step
from backend.core.sandbox import shutdown_sandbox_worker, warmup_sandbox_worker
from backend.core.step_inspector import inspect_step_file
from backend.models import (
    AsrResponse,
    DrawingExportRequest,
    DrawingExportResponse,
    GenerateRequest,
    PlanRequest,
    PlanResponse,
    SessionCreateResponse,
    VersionRecord,
)
from backend.services.asr_service import AsrService, AsrUnavailableError
from backend.services.llm_service import LlmOrchestrator
from backend.services.workspace_manager import ALLOWED_CAD_SUFFIXES, WorkspaceManager


class ConnectionHub:
    """按 session_id 管理 WebSocket 连接，用于实时推送沙箱编译、重试与干涉状态。"""

    def __init__(self) -> None:
        self._sockets: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._sockets[session_id].add(ws)

    def disconnect(self, session_id: str, ws: WebSocket) -> None:
        self._sockets[session_id].discard(ws)
        if not self._sockets[session_id]:
            self._sockets.pop(session_id, None)

    async def broadcast(self, session_id: str, event: dict[str, Any]) -> None:
        payload = {
            **event,
            "timestamp": dt.datetime.now(dt.UTC).isoformat(),
        }
        dead: list[WebSocket] = []
        for ws in list(self._sockets.get(session_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(session_id, ws)


def create_app(
    settings: Settings | None = None,
    llm_orchestrator: LlmOrchestrator | None = None,
    frontend_dist_dir: Path | None = None,
    warmup_sandbox_on_startup: bool = True,
) -> FastAPI:
    """工厂函数：创建并装配 TalkToSTEP FastAPI 应用（便于测试隔离注入）。"""
    cfg = settings or get_settings()
    workspace_mgr = WorkspaceManager(cfg.resolved_workspace_dir)
    orchestrator = llm_orchestrator or LlmOrchestrator(cfg)
    asr_service = AsrService(cfg)
    hub = ConnectionHub()

    dist_dir = (frontend_dist_dir or (PROJECT_ROOT / "frontend" / "dist")).resolve()
    frontend_bundled = (dist_dir / "index.html").is_file()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        warmup_task: asyncio.Task[int | None] | None = None
        if warmup_sandbox_on_startup:
            warmup_task = asyncio.create_task(asyncio.to_thread(warmup_sandbox_worker))
        try:
            yield
        finally:
            if warmup_task is not None and not warmup_task.done():
                with contextlib.suppress(Exception):
                    await warmup_task
            shutdown_sandbox_worker()

    app = FastAPI(
        title="TalkToSTEP API",
        version="0.1.0",
        description="基于 STEP/IGES 3D 视觉锚定与自然语言/语音生成配套结构件与 2D 工程图的本地服务。",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.mount(
        "/files",
        StaticFiles(directory=str(workspace_mgr.workspace_root)),
        name="workspace_files",
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "coordinate_system": "CAD_Z_UP_MM",
            "llm_configured": orchestrator.has_llm,
            "asr_enabled": asr_service.is_available(),
            "frontend_bundled": frontend_bundled,
            "sandbox_mode": "persistent_worker",
        }

    @app.websocket("/ws/sessions/{session_id}")
    async def session_progress_ws(websocket: WebSocket, session_id: str) -> None:
        await hub.connect(session_id, websocket)
        try:
            await websocket.send_json({"type": "status", "stage": "connected", "message": "进度通道已连接"})
            while True:
                # 维持心跳并忽略客户端任意文本
                await websocket.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(session_id, websocket)

    @app.post("/api/sessions/upload", response_model=SessionCreateResponse)
    async def upload_step(file: Annotated[UploadFile, File(...)]) -> SessionCreateResponse:
        if not file.filename:
            raise HTTPException(status_code=400, detail="上传文件缺少文件名")
        safe_name = workspace_mgr.sanitize_filename(file.filename)
        suffix = Path(safe_name).suffix.lower()
        if suffix not in ALLOWED_CAD_SUFFIXES:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型 `{suffix}`，仅支持 .step / .stp / .iges / .igs",
            )

        session = workspace_mgr.create_session()
        original_path = session.original_dir / safe_name
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="上传的 STEP/IGES 文件为空")
        original_path.write_bytes(content)

        try:
            inspection = inspect_step_file(original_path, export_glb_path=session.original_glb_path)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"CAD 文件解析失败: {exc}") from exc

        session.save_metadata(original_path, inspection)
        return SessionCreateResponse(
            session_id=session.session_id,
            source_filename=safe_name,
            glb_url=workspace_mgr.to_file_url(session.original_glb_path),
            inspection=inspection,
            llm_configured=orchestrator.has_llm,
            asr_enabled=asr_service.is_available(),
        )

    @app.post("/api/sessions/sample", response_model=SessionCreateResponse)
    async def load_sample(name: str = Query(default="nema17_motor")) -> SessionCreateResponse:
        allowed_samples = {"nema17", "nema17_motor", "42_motor"}
        if name not in allowed_samples:
            raise HTTPException(status_code=400, detail=f"不支持的内置样例名称: {name}")
        session = workspace_mgr.create_session()
        original_path = session.original_dir / f"{name}.step"
        try:
            generate_sample_step(name, original_path)
            inspection = inspect_step_file(original_path, export_glb_path=session.original_glb_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"内置样例生成失败: {exc}") from exc

        session.save_metadata(original_path, inspection)
        return SessionCreateResponse(
            session_id=session.session_id,
            source_filename=original_path.name,
            glb_url=workspace_mgr.to_file_url(session.original_glb_path),
            inspection=inspection,
            llm_configured=orchestrator.has_llm,
            asr_enabled=asr_service.is_available(),
        )

    @app.get("/api/sessions/{session_id}", response_model=SessionCreateResponse)
    async def get_session_info(session_id: str) -> SessionCreateResponse:
        try:
            session = workspace_mgr.get_session(session_id)
            original_path, inspection = session.load_metadata()
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        return SessionCreateResponse(
            session_id=session.session_id,
            source_filename=original_path.name,
            glb_url=workspace_mgr.to_file_url(session.original_glb_path),
            inspection=inspection,
            llm_configured=orchestrator.has_llm,
            asr_enabled=asr_service.is_available(),
        )

    @app.post("/api/sessions/{session_id}/plan", response_model=PlanResponse)
    async def plan_params(session_id: str, req: PlanRequest) -> PlanResponse:
        try:
            session = workspace_mgr.get_session(session_id)
            _, inspection = session.load_metadata()
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        selected = [
            inspection.element_map[eid]
            for eid in req.selected_element_ids
            if eid in inspection.element_map
        ]
        try:
            await hub.broadcast(session_id, {"type": "status", "stage": "plan", "message": "正在结合选定坐标解析工程参数..."})
            plan = await orchestrator.plan_engineering_params(
                prompt=req.prompt,
                model_bbox=inspection.bbox.model_dump(),
                selected_elements=selected,
                prefer_mode=req.prefer_mode,
            )
            await hub.broadcast(session_id, {"type": "status", "stage": "plan", "message": f"参数解析完成（模式: {plan.mode_used}）。"})
            return plan
        except Exception as exc:
            await hub.broadcast(session_id, {"type": "error", "stage": "plan", "message": str(exc)})
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/generate", response_model=VersionRecord)
    async def generate_part(session_id: str, req: GenerateRequest) -> VersionRecord:
        try:
            session = workspace_mgr.get_session(session_id)
            original_step_path, inspection = session.load_metadata()
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        selected = [
            inspection.element_map[eid]
            for eid in req.selected_element_ids
            if eid in inspection.element_map
        ]

        version_id = session.history.next_version_id()
        vdir = session.history.version_dir(version_id)

        async def progress_cb(event: dict[str, Any]) -> None:
            await hub.broadcast(session_id, event)

        try:
            mode_used, final_code, sbx_res, attempts = await orchestrator.generate_and_execute_with_retry(
                prompt=req.prompt,
                original_step_path=original_step_path,
                model_bbox=inspection.bbox.model_dump(),
                selected_elements=selected,
                params=req.params,
                output_dir=vdir,
                custom_code=req.custom_code,
                progress_cb=progress_cb,
            )
        except Exception as exc:
            await hub.broadcast(session_id, {"type": "error", "stage": "generate", "message": str(exc)})
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not sbx_res.success or sbx_res.part_step_path is None or sbx_res.part_glb_path is None or sbx_res.part_bbox is None:
            err_msg = sbx_res.error or "沙箱建模失败"
            await hub.broadcast(session_id, {"type": "error", "stage": "sandbox", "message": err_msg})
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "build123d 建模失败（已达到最大重试次数或安全拦截）",
                    "error": err_msg,
                    "attempts": [a.model_dump() for a in attempts],
                },
            )

        # 执行真实 OCCT 布尔干涉检查与装配体 STEP 导出
        await hub.broadcast(session_id, {"type": "status", "stage": "interference", "message": "正在执行 OCCT 布尔干涉检查..."})
        interference = check_step_interference(original_step_path, sbx_res.part_step_path)
        assembly_step_path = vdir / "assembly.step"
        export_assembly_step(original_step_path, sbx_res.part_step_path, assembly_step_path)

        record = VersionRecord(
            version_id=version_id,
            created_at=dt.datetime.now(dt.UTC).isoformat(),
            mode_used=mode_used,  # type: ignore[arg-type]
            prompt=req.prompt,
            selected_element_ids=[el.id for el in selected],
            params=req.params,
            code=final_code,
            part_glb_url=workspace_mgr.to_file_url(sbx_res.part_glb_path),
            part_step_url=workspace_mgr.to_file_url(sbx_res.part_step_path),
            assembly_step_url=workspace_mgr.to_file_url(assembly_step_path),
            part_bbox=sbx_res.part_bbox,
            interference=interference,
            attempts=attempts,
        )
        session.history.append_version(record)
        await hub.broadcast(
            session_id,
            {
                "type": "complete",
                "stage": "done",
                "message": f"版本 {version_id} 生成完成：{interference.summary}",
            },
        )
        return record

    @app.get("/api/sessions/{session_id}/versions")
    async def list_versions(session_id: str) -> dict[str, Any]:
        try:
            session = workspace_mgr.get_session(session_id)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        active_id, versions = session.history.list_versions()
        return {
            "active_version_id": active_id,
            "versions": [v.model_dump() for v in versions],
        }

    @app.post("/api/sessions/{session_id}/versions/{version_id}/rollback", response_model=VersionRecord)
    async def rollback_version(session_id: str, version_id: str) -> VersionRecord:
        try:
            session = workspace_mgr.get_session(session_id)
            return session.history.rollback_to(version_id)
        except (FileNotFoundError, ValueError, KeyError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post(
        "/api/sessions/{session_id}/versions/{version_id}/drawing",
        response_model=DrawingExportResponse,
    )
    async def export_version_drawing(
        session_id: str,
        version_id: str,
        req: DrawingExportRequest,
    ) -> DrawingExportResponse:
        try:
            session = workspace_mgr.get_session(session_id)
            original_step_path, _ = session.load_metadata()
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        record = session.history.get_version(version_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"未找到版本: {version_id}")

        vdir = session.history.version_dir(version_id)
        part_step = vdir / "part.step"
        assembly_step = vdir / "assembly.step"
        if not assembly_step.exists():
            export_assembly_step(original_step_path, part_step, assembly_step)

        drawing_dir = vdir / f"drawing_{req.paper_size}"
        title = req.title or record.params.part_name or f"TalkToSTEP_{version_id}"
        bundle = generate_2d_drawing(
            part_step_path=part_step,
            output_dir=drawing_dir,
            title=title,
            paper_size=req.paper_size,
        )

        zip_path = drawing_dir / f"{session_id}_{version_id}_{req.paper_size}_bundle.zip"
        workspace_mgr.build_export_bundle_zip(
            zip_path,
            {
                "part.step": part_step,
                "assembly.step": assembly_step,
                "drawing.dxf": bundle.dxf_path,
                "drawing.svg": bundle.svg_path,
                "drawing.pdf": bundle.pdf_path,
                "script.py": vdir / "script.py",
                "params.json": vdir / "params.json",
            },
        )

        return DrawingExportResponse(
            version_id=version_id,
            paper_size=bundle.paper_size,
            scale_label=bundle.scale_label,
            svg_url=workspace_mgr.to_file_url(bundle.svg_path),
            dxf_url=workspace_mgr.to_file_url(bundle.dxf_path),
            pdf_url=workspace_mgr.to_file_url(bundle.pdf_path),
            part_step_url=workspace_mgr.to_file_url(part_step),
            assembly_step_url=workspace_mgr.to_file_url(assembly_step),
            bundle_zip_url=workspace_mgr.to_file_url(zip_path),
            svg_content=bundle.svg_content,
            dimensions_summary=bundle.dimensions_summary,
        )

    @app.post("/api/asr/transcribe", response_model=AsrResponse)
    async def transcribe_audio(file: Annotated[UploadFile, File(...)]) -> AsrResponse:
        suffix = Path(file.filename or "audio.webm").suffix or ".webm"
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="音频文件为空")
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)
        try:
            return asr_service.transcribe_file(tmp_path)
        except AsrUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    # 若前端已执行 `npm run build`，自动挂载至根路径支持单进程本地运行
    if frontend_bundled:
        app.mount(
            "/",
            StaticFiles(directory=str(dist_dir), html=True),
            name="frontend_spa",
        )

    return app


app = create_app()


def run() -> None:
    """CLI 启动后端 Uvicorn 服务。"""
    settings = get_settings()
    uvicorn.run(
        "backend.main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=False,
    )


if __name__ == "__main__":
    run()
