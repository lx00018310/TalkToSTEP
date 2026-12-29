"""build123d 代码安全隔离沙箱执行器（AST 白名单校验 + 预热常驻独立子进程）。"""

from __future__ import annotations

import ast
import atexit
import contextlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import textwrap
import threading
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

# 单个常驻 Worker 处理达到上限次数后自动轮换重启，防止长时运行内存累积
MAX_JOBS_PER_WORKER = 50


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
    worker_pid: int | None = None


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


_WORKER_SCRIPT = textwrap.dedent(
    """
    import contextlib
    import gc
    import io
    import json
    import os
    import sys
    import traceback
    from pathlib import Path

    project_root = sys.argv[1]
    sys.path.insert(0, project_root)

    # 保存原始协议通道，防止用户脚本内的 print() 污染 JSON 行协议
    _proto_in = sys.stdin
    _proto_out = sys.stdout

    import build123d as b3d
    from backend.core.step_inspector import bbox_to_model, export_shape_to_glb

    def _send(obj):
        _proto_out.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        _proto_out.flush()

    _send({"event": "ready", "pid": os.getpid()})

    for raw_line in _proto_in:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            _send({"ok": False, "error": f"协议解析失败: {exc}", "stdout": "", "pid": os.getpid()})
            continue

        if req.get("cmd") == "shutdown":
            _send({"event": "bye", "pid": os.getpid()})
            break

        stdout_buf = io.StringIO()
        try:
            exec_globals = {
                "__name__": "__sandbox__",
                "b3d": b3d,
                "SELECTED_ELEMENTS": req["selected_elements"],
                "MODEL_BBOX": req["model_bbox"],
                "PARAMS": req["params"],
                "ORIGINAL_STEP_PATH": req["original_step_path"],
            }
            with contextlib.redirect_stdout(stdout_buf):
                exec(compile(req["code"], "<build123d_sandbox>", "exec"), exec_globals, exec_globals)

            result = exec_globals.get("result")
            if result is None:
                raise ValueError("脚本未将生成的实体赋值给变量 `result`")

            if hasattr(result, "part") and isinstance(getattr(result, "part"), b3d.Shape):
                result = result.part
            if not isinstance(result, b3d.Shape):
                raise TypeError(
                    f"`result` 必须是 build123d.Shape/Part/Solid/Compound，实际为 {type(result).__name__}"
                )

            solids = list(result.solids())
            if not solids:
                raise ValueError("生成的 `result` 不包含任何三维实体 (Solid)")
            volume = float(getattr(result, "volume", 0.0))
            if volume <= 1e-4:
                raise ValueError(f"生成的实体体积无效: {volume}")

            out_step = Path(req["out_step_path"])
            out_glb = Path(req["out_glb_path"])
            out_step.parent.mkdir(parents=True, exist_ok=True)
            b3d.export_step(result, str(out_step))
            export_shape_to_glb(result, out_glb, node_name="companion_part")

            _send(
                {
                    "ok": True,
                    "pid": os.getpid(),
                    "volume_mm3": round(volume, 4),
                    "bbox": bbox_to_model(result.bounding_box()).model_dump(),
                    "stdout": stdout_buf.getvalue(),
                }
            )
        except Exception:
            _send(
                {
                    "ok": False,
                    "pid": os.getpid(),
                    "error": traceback.format_exc(),
                    "stdout": stdout_buf.getvalue(),
                }
            )
        finally:
            gc.collect()
    """
).strip()


class PersistentSandboxWorker:
    """管理单个预加载 build123d/OCCT 的独立常驻子进程，消除冷启动延迟并维持严格隔离。"""

    def __init__(self, project_root: Path, max_jobs: int = MAX_JOBS_PER_WORKER) -> None:
        self._project_root = project_root.resolve()
        self._max_jobs = max_jobs
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._script_dir: tempfile.TemporaryDirectory[str] | None = None
        self._resp_queue: queue.Queue[str | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self._jobs_done = 0

    def _is_alive_unlocked(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _drain_queue_unlocked(self) -> None:
        while True:
            try:
                self._resp_queue.get_nowait()
            except queue.Empty:
                break

    def _start_unlocked(self, startup_timeout: float = 30.0) -> None:
        self._kill_unlocked()

        self._script_dir = tempfile.TemporaryDirectory(
            prefix="talktostep_worker_",
            ignore_cleanup_errors=True,
        )
        worker_file = Path(self._script_dir.name) / "sandbox_worker.py"
        worker_file.write_text(_WORKER_SCRIPT, encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"

        self._resp_queue = queue.Queue()
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-u", str(worker_file), str(self._project_root)],
            cwd=tempfile.gettempdir(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        self._proc = proc
        self._jobs_done = 0

        def _reader() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    self._resp_queue.put(line)
            finally:
                self._resp_queue.put(None)

        self._reader_thread = threading.Thread(target=_reader, name="talktostep-sandbox-reader", daemon=True)
        self._reader_thread.start()

        try:
            ready_line = self._resp_queue.get(timeout=startup_timeout)
        except queue.Empty as exc:
            self._kill_unlocked()
            raise RuntimeError(f"沙箱常驻 Worker 启动超时（>{startup_timeout}s）") from exc

        if ready_line is None:
            stderr_text = proc.stderr.read().strip() if proc.stderr else ""
            self._kill_unlocked()
            raise RuntimeError(f"沙箱常驻 Worker 启动异常退出: {stderr_text or '未知错误'}")

        ready_msg = json.loads(ready_line)
        if ready_msg.get("event") != "ready":
            self._kill_unlocked()
            raise RuntimeError(f"沙箱常驻 Worker 握手异常: {ready_msg}")

    def _kill_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
            except (OSError, subprocess.SubprocessError):
                pass
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()
        if self._script_dir is not None:
            with contextlib.suppress(OSError):
                self._script_dir.cleanup()
            self._script_dir = None
        self._jobs_done = 0

    def warmup(self) -> int | None:
        """预热启动独立子进程（幂等），返回 Worker PID。"""
        with self._lock:
            if not self._is_alive_unlocked():
                self._start_unlocked()
            return self._proc.pid if self._proc is not None else None

    def shutdown(self) -> None:
        """优雅关闭并清理常驻 Worker 子进程。"""
        with self._lock:
            if self._is_alive_unlocked() and self._proc is not None and self._proc.stdin is not None:
                try:
                    self._proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=2)
                except (OSError, subprocess.SubprocessError):
                    pass
            self._kill_unlocked()

    def execute(self, payload: dict[str, Any], timeout_seconds: float) -> dict[str, Any]:
        """向常驻独立子进程派发单次建模任务；超时或崩溃时立即强杀并自动回收。"""
        with self._lock:
            if self._jobs_done >= self._max_jobs or not self._is_alive_unlocked():
                self._start_unlocked()

            assert self._proc is not None and self._proc.stdin is not None
            self._drain_queue_unlocked()

            try:
                self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
            except OSError:
                # 管道意外断开时重启一次 Worker 再派发
                self._start_unlocked()
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()

            try:
                resp_line = self._resp_queue.get(timeout=timeout_seconds)
            except queue.Empty as exc:
                self._kill_unlocked()
                raise TimeoutError(f"沙箱执行超时（超过 {timeout_seconds:g} 秒），已终止并回收子进程") from exc

            if resp_line is None:
                stderr_text = ""
                if self._proc is not None and self._proc.stderr is not None:
                    try:
                        stderr_text = self._proc.stderr.read().strip()
                    except OSError:
                        stderr_text = ""
                self._kill_unlocked()
                raise RuntimeError(f"沙箱子进程意外崩溃: {stderr_text or '无 stderr 输出'}")

            self._jobs_done += 1
            return json.loads(resp_line)


_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_WORKER = PersistentSandboxWorker(_PROJECT_ROOT)
atexit.register(_DEFAULT_WORKER.shutdown)


def warmup_sandbox_worker() -> int | None:
    """预热默认沙箱 Worker，返回其子进程 PID。"""
    return _DEFAULT_WORKER.warmup()


def shutdown_sandbox_worker() -> None:
    """主动关闭默认沙箱 Worker。"""
    _DEFAULT_WORKER.shutdown()


def execute_build123d_in_sandbox(
    code: str,
    original_step_path: Path,
    model_bbox: dict[str, Any],
    selected_elements: list[dict[str, Any]],
    params: dict[str, Any],
    output_dir: Path,
    timeout_seconds: int = 45,
) -> SandboxResult:
    """在 AST 校验后的预热独立子进程中执行 build123d 脚本，并产出 STEP 与 GLB。"""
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

    payload = {
        "code": code,
        "original_step_path": str(Path(original_step_path).resolve()),
        "model_bbox": model_bbox,
        "selected_elements": selected_elements,
        "params": params,
        "out_step_path": str(out_step),
        "out_glb_path": str(out_glb),
    }

    try:
        data = _DEFAULT_WORKER.execute(payload, timeout_seconds=float(timeout_seconds))
    except TimeoutError as exc:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return SandboxResult(success=False, duration_ms=elapsed, error=str(exc))
    except Exception as exc:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return SandboxResult(success=False, duration_ms=elapsed, error=f"沙箱运行异常: {exc}")

    elapsed = int((time.perf_counter() - t0) * 1000)
    worker_pid = data.get("pid")
    if data.get("ok") and out_step.exists() and out_glb.exists():
        return SandboxResult(
            success=True,
            duration_ms=elapsed,
            part_step_path=out_step,
            part_glb_path=out_glb,
            part_bbox=BoundingBoxModel.model_validate(data["bbox"]),
            stdout=str(data.get("stdout") or ""),
            worker_pid=worker_pid,
        )

    return SandboxResult(
        success=False,
        duration_ms=elapsed,
        stdout=str(data.get("stdout") or ""),
        error=str(data.get("error") or "沙箱执行失败"),
        worker_pid=worker_pid,
    )
