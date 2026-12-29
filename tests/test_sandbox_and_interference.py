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
