"""集中配置入口：所有配置项一律从环境变量读取。

安全约定
--------
1. 密钥类配置（API Key、内部共享密钥）只从环境变量注入，绝不写死在代码里。
2. 系统环境变量优先级高于 .env 文件，因此 .env 中的密钥字段可以留空，
   由操作系统的用户级/系统级环境变量提供，避免密钥落盘。
   pydantic-settings 的取值优先级：初始化参数 > 环境变量 > .env 文件 > 默认值。
3. 密钥字段统一用 SecretStr 承载，日志、异常与 repr 中只会显示 **********。
4. 启动时不强制校验密钥；真正需要调用模型时用 require_* 方法校验，
   这样单元测试与纯本地功能不依赖密钥也能跑。

用法
----
    from app.core.config import settings

    settings.bailian_model              # "qwen3.8-flash"
    settings.dashscope_api_key.get_secret_value()   # 真实密钥，仅在调用处取用
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ai-python/ 目录的绝对路径。.env 与相对路径类配置都以它为基准，
# 这样无论从仓库根目录还是 ai-python/ 目录启动，解析结果都一致。
AI_PYTHON_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = AI_PYTHON_DIR / ".env"


class Settings(BaseSettings):
    """Verbot AI 服务的全部配置项。"""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- 云端 LLM：阿里云百炼 / DashScope ----------
    dashscope_api_key: SecretStr = SecretStr("")
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    bailian_workspace_id: str = ""
    bailian_model: str = "qwen3.8-flash"
    bailian_model_reasoning: str = "qwen3.8-max"
    bailian_model_vision: str = "qwen3.8-max"
    bailian_enable_thinking: bool = False

    # ---------- 本地兜底模型：llama.cpp + Gemma 4 ----------
    local_llm_enabled: bool = False
    local_llm_base_url: str = "http://127.0.0.1:8090/v1"
    local_llm_model: str = "gemma-4-26b-a4b-q4"

    # ---------- 向量化（默认本地方案，可切百炼） ----------
    bailian_embedding_enabled: bool = False
    bailian_embedding_model: str = "qwen3.7-text-embedding-flash"

    # ---------- MySQL ----------
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_database: str = "verbot"
    mysql_user: str = "root"
    mysql_password: SecretStr = SecretStr("")

    # ---------- Redis ----------
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0

    # ---------- 向量库（本地持久化目录） ----------
    chroma_persist_dir: str = "./data/chroma"

    # ---------- 服务自身 ----------
    service_host: str = "127.0.0.1"
    service_port: int = 8000
    java_api_base_url: str = "http://127.0.0.1:8080"
    internal_key: SecretStr = SecretStr("")
    # WebSocket JWT 签名密钥（与 Java 端 SaToken 共享；留空时 ws.py 退化为只校验
    # 结构与有效期，仅供开发/测试期；生产部署必须配置后启用真实签名校验）
    jwt_secret: SecretStr = SecretStr("")

    # ---------- 语音识别 ASR（云端实时流式为主，本地断网兜底） ----------
    asr_provider: Literal["bailian_streaming", "local"] = "bailian_streaming"
    asr_streaming_url: str = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
    asr_model: str = "qwen-audio-3.1-asr-flash-streaming"
    # 留空表示不指定语种（中英混说时更准）；已知纯中文时填 zh 可提升准确率
    asr_language: str = "zh"
    asr_enable_itn: bool = True
    # 热词以逗号或换行分隔；解析见 asr_hot_word_list
    asr_hot_words: str = ""
    asr_context_prompt: str = ""
    # 本地断网兜底：云端不可达时启用本地识别，保证断网仍能语音输入。
    # 依赖 environment.yml 中的 faster-whisper。
    asr_fallback_enabled: bool = True
    asr_fallback_model_size: str = "base"
    asr_fallback_device: Literal["cpu", "cuda"] = "cpu"

    # ---------- 语音合成 TTS（云端，百炼 DashScope） ----------
    # 实时合成走 WebSocket，与 ASR 共用端点 /api-ws/v1/inference。
    tts_provider: Literal["bailian", "edge"] = "bailian"
    # 注意：model 与 voice 必须同属一个模型系列，混用会返回 InvalidParameter
    bailian_tts_model: str = "qwen-audio-3.1-tts-flash"
    bailian_tts_voice: str = "longanwen_v3.1"
    bailian_tts_format: Literal["mp3", "pcm", "wav", "opus"] = "mp3"
    bailian_tts_sample_rate: int = 24000
    # 指令控制：用自然语言控制语速与情绪，留空表示不启用
    bailian_tts_instruction: str = ""
    # 仅 tts_provider="edge" 时生效
    tts_voice: str = "zh-CN-XiaoxiaoNeural"

    # ---------- 沙箱 ----------
    sandbox_enabled: bool = False
    sandbox_output_dir: str = "../output"

    # ---------- 日志（回调 Java 时遮蔽密钥用） ----------
    log_level: str = "INFO"

    # ---------------- 校验与派生 ----------------

    @field_validator("dashscope_base_url", "java_api_base_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resolved_dashscope_base_url(self) -> str:
        """把 BASE_URL 里的 {WorkspaceId} 占位符替换为真实业务空间 ID。

        未配置业务空间 ID 时，回退到北京地域的通用域名。
        """
        if "{WorkspaceId}" in self.dashscope_base_url and self.bailian_workspace_id:
            return self.dashscope_base_url.replace("{WorkspaceId}", self.bailian_workspace_id)
        return self.dashscope_base_url

    @property
    def chroma_path(self) -> Path:
        """把相对目录解析为绝对路径，避免受启动目录影响。"""
        p = Path(self.chroma_persist_dir)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def sandbox_output_path(self) -> Path:
        p = Path(self.sandbox_output_dir)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def asr_hot_word_list(self) -> list[str]:
        """把 ASR_HOT_WORDS 解析为词表，兼容换行、中英文逗号和分号分隔。"""
        raw = self.asr_hot_words.replace("\r", "\n")
        for sep in ("，", ",", "；", ";"):
            raw = raw.replace(sep, "\n")
        return [w.strip() for w in raw.split("\n") if w.strip()]

    @property
    def mysql_url(self) -> str:
        """SQLAlchemy 连接串（密钥已解码，仅用于建立连接，勿打印）。"""
        return (
            f"mysql+pymysql://{self.mysql_user}:"
            f"{self.mysql_password.get_secret_value()}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    # ---------------- 按需校验 ----------------

    def require_dashscope_key(self) -> str:
        """取用百炼 API Key；未配置时抛出可读错误而不是 401。"""
        key = self.dashscope_api_key.get_secret_value()
        if not key:
            raise RuntimeError(
                "缺少 DASHSCOPE_API_KEY。请设置为系统环境变量后重开终端，"
                "或在 ai-python/.env 中填写。设置方法见 ai-python/.env.example。"
            )
        return key

    def require_internal_key(self) -> str:
        key = self.internal_key.get_secret_value()
        if not key:
            raise RuntimeError("缺少 INTERNAL_KEY，必须与 Java 侧配置保持一致。")
        return key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例。测试时可用 get_settings.cache_clear() 重置。"""
    return Settings()


settings = get_settings()