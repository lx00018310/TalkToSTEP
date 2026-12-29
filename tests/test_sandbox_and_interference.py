"""测试沙箱安全拦截、参数化建模、OCCT 布尔干涉正反例及 LLM 异常自愈循环。"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.config import Settings
from backend.core.interference import check_step_interference, export_assembly_step
from backend.core.sample_parts import generate_nema17_motor_step
from backend.core.sandbox import (
    SandboxSecurityError,
    execute_build123d_in_sandbox,
    validate_code_safety,
)
from backend.core.step_inspector import inspect_step_file
from backend.models import EngineeringParams
from backend.services.llm_service import LlmOrchestrator, generate_parametric_template_code


@pytest.mark.parametrize(
    "malicious_code",
    [
        "import os\nresult = None",
        "from subprocess import Popen\nresult = None",
        "open('secret.txt', 'w')\nresult = None",
        "eval('1+1')\nresult = None",
        "fn = open\nfn('secret.txt', 'w')\nresult = None",
        "x = ().__class__.__bases__[0].__subclasses__()",
    ],
)
def test_sandbox_blocks_unsafe_code(malicious_code: str) -> None:
    with pytest.raises(SandboxSecurityError):
        validate_code_safety(malicious_code)


@pytest.mark.parametrize("part_type", ["l_bracket", "adapter_plate", "flange_collar"])
def test_parametric_templates_zero_interference(tmp_path: Path, part_type: str) -> None:
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(step_path)
    front_plane = next(
        p for p in insp.planes if p.normal[2] > 0.95 and abs(p.center[2] - 40.0) < 0.5
    )
    selected = [front_plane.model_dump(), *[h.model_dump() for h in insp.holes]]
    params = EngineeringParams(
        part_type=part_type,  # type: ignore[arg-type]
        thickness_mm=8.0,
        flange_extension_mm=60.0,
        rib_thickness_mm=5.0,
        clearance_mm=0.2,
    )

    out_dir = tmp_path / f"out_{part_type}"
    sbx = execute_build123d_in_sandbox(
        code=generate_parametric_template_code(),
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=selected,
        params=params.model_dump(),
        output_dir=out_dir,
    )
    assert sbx.success, sbx.error
    assert sbx.part_step_path and sbx.part_step_path.exists()
    assert sbx.part_glb_path and sbx.part_glb_path.exists()

    report = check_step_interference(step_path, sbx.part_step_path)
    assert report.has_interference is False, report.summary
    assert report.interference_volume_mm3 == pytest.approx(0.0, abs=1e-2)

    asm_path = export_assembly_step(step_path, sbx.part_step_path, out_dir / "assembly.step")
    assert asm_path.exists()
    assert asm_path.stat().st_size > 1000


def test_interference_detects_real_collision(tmp_path: Path) -> None:
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(step_path)

    # 故意在电机机身内部 (0, 0, 20) 生成 10x10x10 mm 重叠立方体（理论干涉体积 1000 mm³）
    colliding_code = (
        "import build123d as b3d\n"
        "result = b3d.Pos(0, 0, 20) * b3d.Box(10.0, 10.0, 10.0)\n"
    )
    sbx = execute_build123d_in_sandbox(
        code=colliding_code,
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "collide",
    )
    assert sbx.success, sbx.error
    assert sbx.part_step_path is not None

    report = check_step_interference(step_path, sbx.part_step_path)
    assert report.has_interference is True
    assert report.interference_volume_mm3 == pytest.approx(1000.0, rel=0.02)
    assert report.interference_bbox is not None


@pytest.mark.asyncio
async def test_llm_self_heal_retries_after_sandbox_error(tmp_path: Path) -> None:
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(step_path)

    call_log: list[list[dict[str, str]]] = []

    async def stub_chat(messages: list[dict[str, str]]) -> str:
        call_log.append(messages)
        if len(call_log) == 1:
            # 第一次故意触发运行时异常（除零）
            return "```python\nimport build123d as b3d\nx = 1 / 0\nresult = b3d.Box(10, 10, 10)\n```"
        # 第二次修复并在电机上方无干涉处生成新零件
        return (
            "```python\n"
            "import build123d as b3d\n"
            "result = b3d.Pos(0, 0, 75) * b3d.Box(30.0, 30.0, 6.0)\n"
            "```"
        )

    settings = Settings(WORKSPACE_DIR=str(tmp_path / "ws"), LLM_MAX_RETRIES=3)
    orchestrator = LlmOrchestrator(settings=settings, chat_completion_fn=stub_chat)
    params = EngineeringParams(design_mode="llm")

    mode, final_code, res, attempts = await orchestrator.generate_and_execute_with_retry(
        prompt="生成一个位于电机上方的测试垫块",
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params=params,
        output_dir=tmp_path / "heal_out",
    )

    assert mode == "llm"
    assert res.success is True
    assert len(attempts) == 2
    assert attempts[0].success is False
    assert "ZeroDivisionError" in (attempts[0].error or "")
    assert attempts[1].success is True
    # 确认第二次调用时堆栈已被反馈到消息中
    assert any("ZeroDivisionError" in m["content"] for m in call_log[1])
    assert "b3d.Box(30.0, 30.0, 6.0)" in final_code


def test_persistent_sandbox_worker_reuse_and_stdout_isolation(tmp_path: Path) -> None:
    """验证常驻独立 Worker 复用同一子进程、热态低延迟且正确隔离脚本 print 输出。"""
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(step_path)

    script_a = (
        "import build123d as b3d\n"
        "print('sandbox-log-alpha')\n"
        "result = b3d.Pos(0, 0, 80) * b3d.Box(20.0, 20.0, 5.0)\n"
    )
    script_b = (
        "import build123d as b3d\n"
        "print('sandbox-log-beta')\n"
        "result = b3d.Pos(0, 0, 85) * b3d.Box(25.0, 15.0, 6.0)\n"
    )

    res_a = execute_build123d_in_sandbox(
        code=script_a,
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "reuse_a",
    )
    res_b = execute_build123d_in_sandbox(
        code=script_b,
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "reuse_b",
    )

    assert res_a.success and res_b.success
    assert res_a.worker_pid is not None
    assert res_b.worker_pid == res_a.worker_pid
    assert "sandbox-log-alpha" in res_a.stdout
    assert "sandbox-log-beta" in res_b.stdout
    # 预热复用后第二次执行无需冷启动 OCCT，应在 3 秒以内完成
    assert res_b.duration_ms < 3000


def test_sandbox_timeout_kills_and_recovers_worker(tmp_path: Path) -> None:
    """验证死循环脚本触发超时强杀，且后续任务能自动拉起新 Worker 恢复服务。"""
    step_path = generate_nema17_motor_step(tmp_path / "nema17.step")
    insp = inspect_step_file(step_path)

    # 先确保有一个存活 Worker 并记录其 PID
    before = execute_build123d_in_sandbox(
        code="import build123d as b3d\nresult = b3d.Box(10.0, 10.0, 10.0)\n",
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "before_timeout",
    )
    assert before.success and before.worker_pid is not None

    # 执行死循环，触发 1 秒超时强杀
    hung = execute_build123d_in_sandbox(
        code="while True:\n    pass\n",
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "hung",
        timeout_seconds=1,
    )
    assert hung.success is False
    assert "超时" in (hung.error or "")

    # 紧接着提交正常建模任务，应自动重建新 Worker（PID 变化）并正常产出实体
    recovered = execute_build123d_in_sandbox(
        code="import build123d as b3d\nresult = b3d.Box(12.0, 12.0, 4.0)\n",
        original_step_path=step_path,
        model_bbox=insp.bbox.model_dump(),
        selected_elements=[],
        params={},
        output_dir=tmp_path / "after_timeout",
    )
    assert recovered.success is True, recovered.error
    assert recovered.worker_pid is not None
    assert recovered.worker_pid != before.worker_pid
