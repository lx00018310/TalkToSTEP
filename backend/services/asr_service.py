"""本地离线语音转写服务（可选依赖 faster-whisper）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.config import Settings
from backend.models import AsrResponse


class AsrUnavailableError(RuntimeError):
    """后端离线 ASR 未启用或缺少 faster-whisper 依赖时抛出。"""


class AsrService:
    """封装可选的 Faster-Whisper 本地语音识别，未配置时不伪造结果。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model: Any = None

    def is_available(self) -> bool:
        """检查是否同时开启配置且本机已安装 faster-whisper。"""
        if not self._settings.asr_enabled:
            return False
        try:
            import faster_whisper  # noqa: F401

            return True
        except ImportError:
            return False

    def transcribe_file(self, audio_path: Path, language: str | None = "zh") -> AsrResponse:
        """对上传的音频文件执行本地离线转写。"""
        if not self._settings.asr_enabled:
            raise AsrUnavailableError(
                "后端离线 ASR 未开启（ASR_ENABLED=false）。"
                "可在前端直接按住空格使用浏览器 Web Speech API，或在 .env 开启 ASR_ENABLED=true 并安装 faster-whisper。"
            )
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise AsrUnavailableError(
                "尚未安装可选依赖 faster-whisper。请执行 `uv pip install -e \".[asr]\"` 后重试。"
            ) from exc

        if self._model is None:
            self._model = WhisperModel(
                self._settings.asr_model_size,
                device=self._settings.asr_device,
                compute_type="int8",
            )

        segments, info = self._model.transcribe(str(audio_path), language=language)
        text = "".join(segment.text for segment in segments).strip()
        return AsrResponse(
            text=text,
            language=getattr(info, "language", language),
            engine=f"faster-whisper:{self._settings.asr_model_size}",
        )
