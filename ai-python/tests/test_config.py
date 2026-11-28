"""本文件用途
------------
T0（P1 Wave 1 前置卡）配置层单测：校验新增字段的默认值、解析属性、
SecretStr 脱敏，以及 require_jwt_secret() 的"缺失即抛错"行为。

依据
----
- ``doc/电子规划/p1/P1落地设计.md`` §10.0-§10.5（新增配置项）
- ``doc/架构决策记录.md`` v1.7 D19 / D20 / D32 / D40
- ``doc/电子规划/p1/P1-Wave1任务提示词.md`` T0【动作】第 9 步

运行方式
--------
    conda activate verbot
    cd ai-python
    python -m pytest tests/test_config.py -v
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

# 保证无论从哪个目录运行 pytest，都能 import app 包
AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from pydantic import SecretStr  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402

# 断言默认值前，先清掉可能污染结果的环境变量（.env 已用 _env_file=None 关闭）
_NEW_ENV_NAMES = [
    "JWT_ALGORITHMS",
    "FILE_READ_MAX_MB",
    "FILE_READ_MAX_CHARS",
    "FILE_TYPE_BLOCKLIST",
    "TOOL_RATE_LIMIT_PER_MIN",
    "SANDBOX_TEMP_DIRNAME",
    "WEB_SCRAPE_ALLOWED_DOMAINS",
    "WEB_SCRAPE_ALLOWED_PORTS",
    "WEB_SCRAPE_MAX_RESPONSE_MB",
    "WEB_SCRAPE_TIMEOUT_CONNECT",
    "WEB_SCRAPE_TIMEOUT_READ",
    "VOICE_UPLOAD_MAX_MB",
    "VOICE_UPLOAD_MAX_SECONDS",
    "ASR_LOCAL_BASE_URL",
    "ASR_PROVIDER",
    "ASR_FALLBACK_ENABLED",
    "ASR_FALLBACK_MODEL_SIZE",
    "ASR_FALLBACK_DEVICE",
]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in _NEW_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    yield


def fresh_settings(**kwargs) -> Settings:
    """构造一个不受 .env 影响、且可显式覆盖字段的 Settings。"""
    return Settings(_env_file=None, **kwargs)


# ---------- 1. 新增字段默认值（5 组 15 项）----------
def test_new_field_defaults():
    s = fresh_settings()
    # JWT
    assert s.jwt_algorithms == "HS256"
    # L1 沙箱：文件与限流
    assert s.file_read_max_mb == 100
    assert s.file_read_max_chars == 20000
    assert s.file_type_blocklist == ".exe,.bat,.ps1,.cmd,.com,.scr"
    assert s.tool_rate_limit_per_min == 60
    assert s.sandbox_temp_dirname == "verbot"
    # L1 沙箱：出站校验
    assert s.web_scrape_allowed_domains == ""
    assert s.web_scrape_allowed_ports == "80,443"
    assert s.web_scrape_max_response_mb == 10
    assert s.web_scrape_timeout_connect == 5.0
    assert s.web_scrape_timeout_read == 15.0
    # 语音上传
    assert s.voice_upload_max_mb == 5
    assert s.voice_upload_max_seconds == 60
    # D40 本地通道地址
    assert s.asr_local_base_url == ""


# ---------- 2. asr_fallback_enabled 默认已改为 False（依据 D20/D40）----------
def test_asr_fallback_disabled_by_default():
    assert fresh_settings().asr_fallback_enabled is False


# ---------- 3~6. 四个解析属性：多种分隔符 / 空值 ----------
def test_jwt_algorithm_list():
    assert fresh_settings(jwt_algorithms="HS256, HS512").jwt_algorithm_list == ["HS256", "HS512"]
    assert fresh_settings(jwt_algorithms="HS256;HS384").jwt_algorithm_list == ["HS256", "HS384"]
    assert fresh_settings(jwt_algorithms="   ").jwt_algorithm_list == []


def test_file_type_blocklist_set_lowercased_and_dotted():
    s = fresh_settings(file_type_blocklist="EXE, .Bat; ps1，，.CMD")
    assert s.file_type_blocklist_set == frozenset({".exe", ".bat", ".ps1", ".cmd"})
    assert all(t.startswith(".") and t == t.lower() for t in s.file_type_blocklist_set)


def test_web_scrape_allowed_domain_list_multi_separator():
    raw = "Example.com，HTTP://Foo.com/Path;bar.com\nBaz.com?x=1  "
    s = fresh_settings(web_scrape_allowed_domains=raw)
    assert s.web_scrape_allowed_domain_list == ["example.com", "foo.com", "bar.com", "baz.com"]


def test_web_scrape_allowed_port_set():
    s = fresh_settings(web_scrape_allowed_ports="80, 443; 8080，abc")
    assert s.web_scrape_allowed_port_set == frozenset({80, 443, 8080})
    assert fresh_settings(web_scrape_allowed_ports="").web_scrape_allowed_port_set == frozenset()


# ---------- 7. sandbox_temp_path 基于系统临时目录、绝对路径 ----------
def test_sandbox_temp_path():
    s = fresh_settings(sandbox_temp_dirname="verbot")
    p = s.sandbox_temp_path
    assert p.is_absolute()
    assert p.name == "verbot"
    assert str(Path(tempfile.gettempdir())) in str(p)


# ---------- 8. voice_upload_max_bytes 换算 ----------
def test_voice_upload_max_bytes():
    assert fresh_settings(voice_upload_max_mb=5).voice_upload_max_bytes == 5 * 1024 * 1024
    assert fresh_settings(voice_upload_max_mb=0).voice_upload_max_bytes == 0


# ---------- 9. require_jwt_secret() 缺失即抛错 ----------
def test_require_jwt_secret_raises_when_missing():
    s = fresh_settings(jwt_secret=SecretStr(""), jwt_algorithms="HS256")
    with pytest.raises(RuntimeError):
        s.require_jwt_secret()


def test_require_jwt_secret_returns_value():
    assert fresh_settings(jwt_secret=SecretStr("top-secret")).require_jwt_secret() == "top-secret"


# ---------- 10. 密钥字段在 repr/str 中不出现明文 ----------
def test_secret_fields_not_leaked():
    s = fresh_settings(
        dashscope_api_key=SecretStr("sk-LEAK-123"),
        jwt_secret=SecretStr("jwt-LEAK-456"),
        internal_key=SecretStr("ik-LEAK-789"),
        mysql_password=SecretStr("pw-LEAK-000"),
    )
    blob = repr(s) + str(s) + repr(s.model_dump())
    for leaked in ("sk-LEAK-123", "jwt-LEAK-456", "ik-LEAK-789", "pw-LEAK-000"):
        assert leaked not in blob


# ---------- 11. D40：本地通道地址规范化 ----------
def test_asr_local_base_url_normalized():
    assert fresh_settings(asr_local_base_url="").asr_local_base_url_normalized == ""
    assert fresh_settings(asr_local_base_url="   ").asr_local_base_url_normalized == ""
    assert (
        fresh_settings(asr_local_base_url="  http://127.0.0.1:8770/  ").asr_local_base_url_normalized
        == "http://127.0.0.1:8770"
    )
    assert (
        fresh_settings(asr_local_base_url="http://127.0.0.1:10095").asr_local_base_url_normalized
        == "http://127.0.0.1:10095"
    )


# ---------- 12. D40：双通道判定入口 + 既有取值/类型未被改动 ----------
def test_asr_uses_local_channel_and_provider_values():
    assert fresh_settings(asr_provider="local").asr_uses_local_channel is True
    assert fresh_settings(asr_provider="bailian_streaming").asr_uses_local_channel is False
    # asr_provider 的默认取值不得被改成 "cloud"
    assert fresh_settings().asr_provider == "bailian_streaming"


def test_fallback_model_size_and_device_unchanged():
    s = fresh_settings()
    assert s.asr_fallback_model_size == "base"
    assert s.asr_fallback_device == "cpu"


# ---------- 13. get_settings() 单例与 cache_clear 可用 ----------
def test_get_settings_singleton_and_cache_clear():
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()


# ---------- 14. R-03：Redis requirepass 口令（默认空 / env 解析 / 脱敏） ----------
def test_redis_password_default_is_empty(monkeypatch: pytest.MonkeyPatch):
    """未配置 REDIS_PASSWORD 时为空 SecretStr（兼容无密码实例）。"""
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    s = fresh_settings()
    assert s.redis_password.get_secret_value() == ""
    # state.create_redis 的取用方式：空串 → None（不发 AUTH）
    assert (s.redis_password.get_secret_value() or None) is None


def test_redis_password_parsed_from_env_and_masked(monkeypatch: pytest.MonkeyPatch):
    """REDIS_PASSWORD 经环境变量注入；repr/str/model_dump 中不出现明文。"""
    monkeypatch.setenv("REDIS_PASSWORD", "ci-redis-secret-9f3")
    s = fresh_settings()
    assert s.redis_password.get_secret_value() == "ci-redis-secret-9f3"
    blob = repr(s) + str(s) + repr(s.model_dump())
    assert "ci-redis-secret-9f3" not in blob

# ---------- 15. R-03P：权限默认开启 + shadow 模式（默认值可被环境覆盖） ----------
def test_ag_permission_defaults_secure(monkeypatch: pytest.MonkeyPatch):
    """R-03：权限默认开启，先 shadow（只记录不拦截），workspace_write 模式不变。"""
    for name in (
        "AG_PERMISSION_ENABLED",
        "AG_PERMISSION_ENFORCE_MODE",
        "AG_PERMISSION_MODE",
    ):
        monkeypatch.delenv(name, raising=False)
    s = fresh_settings()
    assert s.ag_permission_enabled is True
    assert s.ag_permission_enforce_mode == "shadow"
    assert s.ag_permission_mode == "workspace_write"


def test_ag_permission_enforce_mode_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AG_PERMISSION_ENFORCE_MODE", "enforce")
    s = fresh_settings()
    assert s.ag_permission_enforce_mode == "enforce"
    # Literal 校验：非法值必须启动即失败（不静默回退）。
    monkeypatch.setenv("AG_PERMISSION_ENFORCE_MODE", "bypass")
    with pytest.raises(Exception):
        fresh_settings()
