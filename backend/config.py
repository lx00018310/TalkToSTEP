"""TalkToSTEP 统一配置加载模块。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """应用运行时配置，优先读取环境变量与根目录 .env 文件。"""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenAI-compatible 大模型配置
    llm_base_url: str = Field(default="https://api.deepseek.com/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_model: str = Field(default="deepseek-chat", alias="LLM_MODEL")
    llm_timeout_seconds: float = Field(default=90.0, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=3, alias="LLM_MAX_RETRIES")

    # 本地语音转文字（可选 Faster-Whisper）
    asr_enabled: bool = Field(default=False, alias="ASR_ENABLED")
    asr_model_size: str = Field(default="small", alias="ASR_MODEL_SIZE")
    asr_device: str = Field(default="cpu", alias="ASR_DEVICE")

    # 后端服务与沙箱设置
    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    sandbox_timeout_seconds: int = Field(default=45, alias="SANDBOX_TIMEOUT_SECONDS")
    workspace_dir: str = Field(default="backend/workspace", alias="WORKSPACE_DIR")
    cors_allow_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ALLOW_ORIGINS",
    )

    @property
    def resolved_workspace_dir(self) -> Path:
        """返回解析后的绝对工作区路径，并确保目录存在。"""
        path = Path(self.workspace_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cors_origins_list(self) -> list[str]:
        """返回 CORS 允许源列表。"""
        return [item.strip() for item in self.cors_allow_origins.split(",") if item.strip()]

    @property
    def llm_configured(self) -> bool:
        """判断是否已配置真实 LLM API 密钥。"""
        return bool(self.llm_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取缓存后的配置实例。"""
    return Settings()
