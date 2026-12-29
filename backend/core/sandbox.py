"""build123d 代码安全隔离沙箱执行器（AST 白名单校验 + 独立子进程限时运行）。"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.models import BoundingBoxModel

ALLOWED_IMPORT_ROOTS = {
    "build123d",
    "math",
    "numpy",
    "typing",
    "dataclasses",
    "itertools",
    "functools",
    "statistics",
}

FORBIDDEN_CALL_NAMES = {
    "eval",
    "exec",
    "compile",
    "open",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
}

FORBIDDEN_ATTR_PREFIXES = (
    "__subclasses__",
    "__bases__",
    "__globals__",
    "__builtins__",
    "__code__",
    "__import__",
)


class SandboxSecurityError(ValueError):
    """脚本未通过 AST 安全静态检查时抛出。"""


@dataclass
class SandboxResult:
    """沙箱执行结果。"""

    success: bool
    duration_ms: int
    part_step_path: Path | None = None
    part_glb_path: Path | None = None
    part_bbox: BoundingBoxModel | None = None
    stdout: str = ""
    error: str | None = None


def validate_code_safety(code: str) -> None:
    """对 build123d 建模代码执行静态 AST 白名单校验。"""
    if not code or not code.strip():
        raise SandboxSecurityError("建模脚本为空")

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise SandboxSecurityError(f"Python 语法错误: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in ALLOWED_IMPORT_ROOTS:
                    raise SandboxSecurityError(f"禁止导入非白名单模块: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                raise SandboxSecurityError("沙箱脚本禁止使用相对导入")
            root = (node.module or "").split(".")[0]
            if root not in ALLOWED_IMPORT_ROOTS:
                raise SandboxSecurityError(f"禁止导入非白名单模块: {node.module}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_CALL_NAMES:
            raise SandboxSecurityError(f"禁止引用或调用危险内置符号: {node.id}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_NAMES:
                raise SandboxSecurityError(f"禁止调用危险内置函数: {node.func.id}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTR_PREFIXES:
            raise SandboxSecurityError(f"禁止访问受限双下划线属性: {node.attr}")


_RUNNER_TEMPLATE = textwrap.dedent(
    """
    import json
    import sys
    import traceback
    from pathlib import Path

    # 将仓库根目录加入 sys.path 以便复用统一的 GLB 导出函数
    sys.path.insert(0, {project_root!r})

    import build123d as b3d
    from backend.core.step_inspector import bbox_to_model, export_shape_to_glb

    payload = json.loads(Path({context_file!r}).read_text(encoding="utf-8"))
    code_text = Path({code_file!r}).read_text(encoding="utf-8")

    # 仅向用户脚本暴露受控上下文与只读路径
    exec_globals = {{
        "__name__": "__sandbox__",
        "b3d": b3d,
        "SELECTED_ELEMENTS": payload["selected_elements"],
        "MODEL_BBOX": payload["model_bbox"],
        "PARAMS": payload["params"],
        "ORIGINAL_STEP_PATH": payload["original_step_path"],
    }}

    try:
        exec(compile(code_text, "<build123d_sandbox>", "exec"), exec_globals, exec_globals)
        result = exec_globals.get("result")
        if result is None:
            raise ValueError("脚本未将生成的实体赋值给变量 `result`")

        # 兼容 BuildPart 上下文对象
        if hasattr(result, "part") and isinstance(getattr(result, "part"), b3d.Shape):
            result = result.part
        if not isinstance(result, b3d.Shape):
            raise TypeError(f"`result` 必须是 build123d.Shape/Part/Solid/Compound，实际为 {{type(result).__name__}}")

        solids = list(result.solids())
        if not solids:
            raise ValueError("生成的 `result` 不包含任何三维实体 (Solid)")
        volume = float(getattr(result, "volume", 0.0))
        if volume <= 1e-4:
            raise ValueError(f"生成的实体体积无效: {{volume}}")

        out_step = Path(payload["out_step_path"])
        out_glb = Path(payload["out_glb_path"])
        out_step.parent.mkdir(parents=True, exist_ok=True)
        b3d.export_step(result, str(out_step))
        export_shape_to_glb(result, out_glb, node_name="companion_part")

        summary = {{
            "ok": True,
            "volume_mm3": round(volume, 4),
            "bbox": bbox_to_model(result.bounding_box()).model_dump(),
        }}
        Path(payload["result_file"]).write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    except Exception:
        tb = traceback.format_exc()
        Path(payload["result_file"]).write_text(
            json.dumps({{"ok": False, "error": tb}}, ensure_ascii=False),
            encoding="utf-8",
        )
        sys.exit(1)
    """
).strip()


def execute_build123d_in_sandbox(
    code: str,
    original_step_path: Path,
    model_bbox: dict[str, Any],
    selected_elements: list[dict[str, Any]],
    params: dict[str, Any],
    output_dir: Path,
    timeout_seconds: int = 45,
) -> SandboxResult:
    """在独立子进程中执行经过 AST 校验的 build123d 脚本，并产出 STEP 与 GLB。"""
    t0 = time.perf_counter()
    try:
        validate_code_safety(code)
    except SandboxSecurityError as exc:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return SandboxResult(success=False, duration_ms=elapsed, error=f"沙箱安全拦截: {exc}")

    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    out_step = output_dir / "part.step"
    out_glb = output_dir / "part.glb"
    project_root = Path(__file__).resolve().parent.parent.parent

    with tempfile.TemporaryDirectory(prefix="talktostep_sbx_") as tmpdir:
        tmp = Path(tmpdir)
        code_file = tmp / "user_script.py"
        context_file = tmp / "context.json"
        result_file = tmp / "result.json"
        runner_file = tmp / "runner.py"

        code_file.write_text(code, encoding="utf-8")
        context_file.write_text(
            json.dumps(
                {
                    "original_step_path": str(Path(original_step_path).resolve()),
                    "model_bbox": model_bbox,
                    "selected_elements": selected_elements,
                    "params": params,
                    "out_step_path": str(out_step),
                    "out_glb_path": str(out_glb),
                    "result_file": str(result_file),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        runner_file.write_text(
            _RUNNER_TEMPLATE.format(
                project_root=str(project_root),
                context_file=str(context_file),
                code_file=str(code_file),
            ),
            encoding="utf-8",
        )

        try:
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(runner_file)],
                cwd=str(tmp),
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return SandboxResult(
                success=False,
                duration_ms=elapsed,
                error=f"沙箱执行超时（超过 {timeout_seconds} 秒）",
            )

        elapsed = int((time.perf_counter() - t0) * 1000)
        if result_file.exists():
            data = json.loads(result_file.read_text(encoding="utf-8"))
            if data.get("ok") and out_step.exists() and out_glb.exists():
                return SandboxResult(
                    success=True,
                    duration_ms=elapsed,
                    part_step_path=out_step,
                    part_glb_path=out_glb,
                    part_bbox=BoundingBoxModel.model_validate(data["bbox"]),
                    stdout=proc.stdout,
                )
            return SandboxResult(
                success=False,
                duration_ms=elapsed,
                stdout=proc.stdout,
                error=data.get("error") or proc.stderr or f"沙箱退出码 {proc.returncode}",
            )

        return SandboxResult(
            success=False,
            duration_ms=elapsed,
            stdout=proc.stdout,
            error=proc.stderr.strip() or f"沙箱子进程异常终止，退出码 {proc.returncode}",
        )
