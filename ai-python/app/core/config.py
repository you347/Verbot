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

import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ai-python/ 目录的绝对路径。.env 与相对路径类配置都以它为基准，
# 这样无论从仓库根目录还是 ai-python/ 目录启动，解析结果都一致。
AI_PYTHON_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = AI_PYTHON_DIR / ".env"

#: 演示基线一键打开的开关（显式单独配置优先）。
DEMO_BASELINE_FLAGS: tuple[str, ...] = (
    "memory_extraction_enabled",
    "memory_recall_enabled",
    "context_compression_enabled",
    "ag_subagent_delegate_enabled",
)


class Settings(BaseSettings):
    """Verbot AI 服务的全部配置项。"""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- 开箱即用演示基线（VERBOT_DEMO_BASELINE=true 一键启用） ----------
    # 只影响本地演示/联调：打开后把记忆抽取/召回、上下文压缩、delegate 一并启用，
    # 避免「能力都写好了但默认全关」导致演示看不到真实体验。
    # 单个开关若被显式设置（环境变量 / .env / 构造参数），以显式值为准（可用于回滚）。
    # 字段本身的默认值仍保持 False，不改变生产默认与既有单测断言。
    demo_baseline_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VERBOT_DEMO_BASELINE", "DEMO_BASELINE_ENABLED", "demo_baseline_enabled"
        ),
    )

    # ---------- 云端 LLM：阿里云百炼 / DashScope ----------
    dashscope_api_key: SecretStr = SecretStr("")
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    bailian_workspace_id: str = ""
    bailian_model: str = "qwen3.8-flash"
    bailian_model_reasoning: str = "qwen3.8-max"
    bailian_model_vision: str = "qwen3.8-max"
    bailian_enable_thinking: bool = False
    #: LLM 单次请求超时（秒）：chat/vision 档；reasoning 档可用单独的更长超时。
    #: 超时由 app.core.network_retry 按可重试错误退避重试，不会直接失败。
    llm_timeout_seconds: float = 60.0
    llm_reasoning_timeout_seconds: float = 180.0

    # ---------- 本地兜底模型：llama.cpp + Gemma 4 ----------
    local_llm_enabled: bool = False
    local_llm_base_url: str = "http://127.0.0.1:8090/v1"
    local_llm_model: str = "gemma-4-26b-a4b-q4"

    # ---------- Kwey 知识库（Agent Link REST，单向 Verbot → Kwey） ----------
    # 4 个 kwey_* 工具经 POST /api/agent/tool 调用；token 只从环境变量读，禁止入库/日志明文。
    kwey_base_url: str = "http://127.0.0.1:17630"
    kwey_agent_token: SecretStr = SecretStr("")
    kwey_timeout_seconds: float = 10.0

    # ---------- 向量化（P3 定为百炼云端，见 P3落地设计 L1-P3-5 / D-P3-16） ----------
    # 默认关闭只为「不配 key 也能跑单测」；运行时由 .env 置 true 打开，缺 key 会显式报错。
    bailian_embedding_enabled: bool = False
    bailian_embedding_model: str = "qwen3.7-text-embedding-flash"
    # 实测该模型只支持 1024 / 512 两档，传 2048 会被静默钳制成 1024，因此必须校验返回维度
    bailian_embedding_dim: int = 1024
    # 实测批量上限 25（text-embedding-v3/v4 只有 10）
    bailian_embedding_batch: int = 25

    # ---------- MySQL ----------
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3307
    mysql_database: str = "verbot"
    mysql_user: str = "root"
    mysql_password: SecretStr = SecretStr("")

    # ---------- Redis ----------
    redis_host: str = "127.0.0.1"
    redis_port: int = 6380
    redis_db: int = 0
    #: Redis requirepass 口令（compose 侧 ${REDIS_PASSWORD:?} 必填）。
    #: 默认空串 = 兼容尚未配置口令的本机 Redis；设置后 state.create_redis 会传 password。
    #: SecretStr：日志/repr 中只显示 **********，真实值仅在建连处 get_secret_value()。
    redis_password: SecretStr = SecretStr("")
    #: Redis 建连/读写超时（秒）：避免 Redis 不可用时请求无限等待（多实例总线/claim 降级依赖）。
    redis_socket_connect_timeout_seconds: float = 2.0
    redis_socket_timeout_seconds: float = 2.0

    # ---------- 向量库（本地持久化目录） ----------
    chroma_persist_dir: str = "./data/chroma"

    # ---------- 服务自身 ----------
    service_host: str = "127.0.0.1"
    service_port: int = 8000
    java_api_base_url: str = "http://127.0.0.1:8082"

    # ---------- 安全加固（P1：M-03 / M-04） ----------
    #: FastAPI 文档端点（/docs、/redoc、/openapi.json）默认关闭，避免发布环境暴露
    #: 完整接口清单与参数结构；本地排障时设 VERBOT_API_DOCS_ENABLED=true 临时打开。
    api_docs_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VERBOT_API_DOCS_ENABLED", "API_DOCS_ENABLED", "api_docs_enabled"
        ),
    )
    #: /metrics 只允许回环访问：桌面端没有抓取方，暴露出去只会降低攻击者侦察成本。
    metrics_local_only: bool = True
    #: 内部接口来源限制：true = 回环 + 私网（兼容 Docker 容器网段）；
    #: false = 只允许回环。公网来源一律拒绝，密钥正确也不例外。
    internal_allow_private_network: bool = True
    #: SE-6B clarify 判据（JSON 数组字符串；空 = 不启用澄清，节点直通）。
    #: 业务判据默认由用户/产品裁决后再注入部署环境，代码不硬编码判据。
    clarify_criteria_json: str = ""
    # 环境变量别名：VERBOT_INTERNAL_KEY（Java 侧统一命名）优先，
    # INTERNAL_KEY（旧部署/.env）兼容；字段名本身保留以兼容按关键字构造。
    internal_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "VERBOT_INTERNAL_KEY", "INTERNAL_KEY", "internal_key"
        ),
    )
    # 密钥分域（M-04）：Java -> Python 内部接口拆成两条通道，各用一把钥匙。
    # - internal_task_key     ：任务/执行通道（下发执行、停止、恢复、许可、终端命令等）
    # - internal_callback_key ：回调/辅助通道（记忆检索与索引、会话压缩、集成状态、Agent 草稿等）
    # 任一为空时该通道回退 internal_key（兼容旧部署）；两把都配置后主钥不再万能，
    # 泄漏一把只影响一个域（见 doc/安全最佳实践报告 M-04）。
    internal_task_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "VERBOT_INTERNAL_KEY_TASK", "INTERNAL_KEY_TASK", "internal_task_key"
        ),
    )
    internal_callback_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "VERBOT_INTERNAL_KEY_CALLBACK",
            "INTERNAL_KEY_CALLBACK",
            "internal_callback_key",
        ),
    )
    # WebSocket JWT 签名密钥（与 Java 端 SaToken 共享；缺失时 ws.py 的签名校验
    # 【fail-closed】直接拒绝连接，绝不退化为只校验结构；生产部署必须配置）
    jwt_secret: SecretStr = SecretStr("")
    # 允许的 JWT 签名算法列表（逗号分隔），需与 Java 侧一致；解析见 jwt_algorithm_list
    jwt_algorithms: str = "HS256"

    # ---------- WebSocket 连接 ticket（V2-A6，additive） ----------
    # 前端连接 WS 前先调 Java POST /api/v1/ws-ticket 换取短期一次性 ticket；
    # WS URL 只带 ?ticket=，用户 JWT 不再出现在 URL。
    # 旧 ?token=JWT 默认拒绝；仅在迁移窗口显式置 true 临时放行（前后端同版本切换）。
    ws_allow_jwt_query: bool = False
    # 流式语音旧 ?token=JWT 迁移开关（#2）：默认拒绝，改用 POST /api/v1/voice-ticket 的独立短票。
    voice_stream_allow_jwt_query: bool = False
    # ticket 最长有效期（秒）：硬上限 60，超出按 60 处理（见 routers/ws.py）。
    ws_ticket_ttl_seconds: int = 60
    # 一次性消费的 Redis 键前缀（jti 去重；Python 用 SET NX EX 原子消费）。
    ws_ticket_jti_key_prefix: str = "ws:ticket:jti:"

    # ---------- WebSocket 跨实例广播 / 事件回放（多实例部署） ----------
    # 开启后事件经 Redis Pub/Sub 广播到所有实例，并写入按 stream_id 分组的
    # 事件日志（Redis List + TTL/长度上限），供断线重连按 last_seq 补发。
    # Redis 不可用时自动降级为本进程直推 + 进程内有限回放，不阻塞主链路。
    ws_cross_instance_enabled: bool = True
    ws_broadcast_channel: str = "verbot:ws:broadcast"
    ws_control_channel: str = "verbot:ws:control"
    ws_control_reply_channel: str = "verbot:ws:control:reply"
    ws_event_journal_key_prefix: str = "verbot:ws:journal:"
    ws_stream_seq_key_prefix: str = "verbot:ws:seq:"
    #: 事件日志保留时长（秒）与单流最大条数（回放窗口）。
    ws_event_journal_ttl_seconds: int = 1800
    ws_event_journal_max_events: int = 500

    # ---------- LLM 流式输出（assistant_delta） ----------
    # 开启后 ReAct 最终回复按 token 增量经 WS 推送；模型不支持 astream 时自动回退 ainvoke。
    llm_streaming_enabled: bool = True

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
    # 兜底开关：依据 ADR D20 + D40，本开关表示【主通道失败时是否自动切到另一条通道】
    # （云端主 → 切本地；本地主 → 切云端）。默认关闭，断网演示或排障时才手动启用，
    # 平时不做无谓的失败重试、不拖慢主链路。
    asr_fallback_enabled: bool = False
    # D40 后【仅兼容保留】：本地通道型号由 G0-7 固定为 SenseVoice-Small，
    # 本字段不再被新代码读取。
    asr_fallback_model_size: str = "base"
    # D40 后语义变化：作用于【本地语音独立服务】的部署设备，
    # 不再是本进程内加载模型的设备。
    asr_fallback_device: Literal["cpu", "cuda"] = "cpu"

    # ---------- 语音合成 TTS（云端，百炼 DashScope） ----------
    # 实时合成走 WebSocket，与 ASR 共用端点 /api-ws/v1/inference。
    # edge-tts 分支已废弃（ADR D19 定为百炼 TTS），仅兼容保留，勿在新代码中使用。
    tts_provider: Literal["bailian", "edge", "breeze"] = "bailian"
    # 注意：model 与 voice 必须同属一个模型系列，混用会返回 InvalidParameter
    bailian_tts_model: str = "qwen-audio-3.1-tts-flash"
    bailian_tts_voice: str = "longanwen_v3.1"
    bailian_tts_format: Literal["mp3", "pcm", "wav", "opus"] = "mp3"
    bailian_tts_sample_rate: int = 24000
    # 指令控制：用自然语言控制语速与情绪，留空表示不启用
    bailian_tts_instruction: str = ""
    # 仅 tts_provider="edge" 时生效；edge 分支已废弃（ADR D19），仅兼容保留
    tts_voice: str = "zh-CN-XiaoxiaoNeural"

    # ---------- 语音合成 TTS（本地 Breeze-TTS-2.cpp，OpenAI 兼容 JSON 路径） ----------
    # 单请求串行；服务端原生输出 MP3（shine，48 kHz/80 kbps），无需本地再编码。
    # 音色由 POST /v1/voices 克隆后常驻（默认 verbot），运行期只传 voice_id + text。
    breeze_tts_base_url: str = "http://127.0.0.1:8080"
    breeze_tts_voice_id: str = "verbot"
    breeze_tts_format: Literal["mp3", "wav"] = "mp3"
    # 语气/演绎指令，留空则用服务端默认（Speak clearly and naturally.）
    breeze_tts_instruction: str = ""
    breeze_tts_seed: int = 42
    # >1 启用 classifier free guidance：整条管线跑两遍，更贴指令也慢一倍。
    # 服务端默认 --parallel 1，guidance 要占两个槽位，会让请求直接 409；默认保持 1.0。
    breeze_tts_cfg_scale: float = 1.0
    # 长文本按句号边界切段长度；0 表示整段一次生成（不建议）
    breeze_tts_split_chars: int = 500
    breeze_tts_timeout_seconds: float = 60.0
    # 服务端不校验 Authorization，保留字段只为将来加反代鉴权
    breeze_tts_api_key: SecretStr = SecretStr("")

    # ---------- 沙箱 ----------
    sandbox_enabled: bool = False
    sandbox_output_dir: str = "../output"

    # ---------- 沙箱执行并发与取消（V2-B2，additive） ----------
    # 进程内同时运行的沙箱任务上限。默认 2：单个执行容器固定 0.5 CPU / 256MB，
    # 留出宿主、Java、Python 服务与交互余量；需要吞吐时再按部署机规格调高。
    sandbox_max_concurrent: int = 2
    # 工具层执行超时（秒）：与 runner 内部 120 秒契约取**更严者**；
    # 0 表示只依赖 runner 内部超时（仍为 120 秒）。
    sandbox_exec_timeout_seconds: int = 120
    # 超过并发上限时的策略：wait = 排队等待（默认）；reject = 立即返回「沙箱繁忙」。
    sandbox_queue_policy: Literal["wait", "reject"] = "wait"
    # 排队最长等待（秒），仅 wait 策略生效；0 = 无限等待（stop/取消仍可打断）。
    sandbox_queue_timeout_seconds: float = 0.0

    # ---------- Harness 后台 Job（H3A-P2；字段名即 env 名，R-Batch3A §3.5） ----------
    # 默认全关：关闭时 ``background=true`` 显式失败（不静默改同步），
    # lifespan 不启动 Manager、不检查 spool。
    harness_jobs_enabled: bool = False
    harness_spool_dir: str = "../.run/harness-spool"
    harness_job_max_concurrent: int = 2
    harness_heartbeat_seconds: int = 5
    harness_output_max_bytes_per_stream: int = 10485760
    harness_output_max_bytes_per_job: int = 20971520
    harness_output_max_api_bytes: int = 65536
    harness_output_retention_hours: int = 24
    harness_background_default_timeout_seconds: int = 900
    harness_background_max_timeout_seconds: int = 3600
    # ---------------- H3B-P：容器对账（默认关闭，运维显式开启） ----------------
    # 作用：清理带 ``verbot.managed=true`` 标签的**失主**容器（Java 侧已无
    # running/cancel_requested 记录），不写 Java 状态、不重跑 Job、不碰非 managed 容器。
    #
    # 【默认关闭的理由】kill 容器属于破坏性运维动作，误杀会直接中断用户正在跑的后台任务；
    # 正确性依赖「Java 的 active 列表可信」，而这条假设只在 Java 与执行面同一套库/同一时刻
    # 成立。因此默认 False，由部署侧显式开启并承担该假设。
    #
    # 【开启条件】（同时满足才建议开）
    #   1. Java 与 Python 指向同一个 MySQL（不是读写分离从库、不是回滚前的旧库）；
    #   2. Java 侧 harness_jobs 未被清库/重建，running 计数与实际执行基本一致；
    #   3. 已接受「对账是兜底清理，不是强一致」——不承诺秒级收敛。
    #
    # 【推荐配置】harness_reconcile_enabled=true 且 interval=300（5 分钟）。
    #   低于 60s 收益很小，却放大与 Java 状态切换的竞争窗口；0 只在进程启动时跑一次，
    #   长跑进程等同「基本不对账」。
    #
    # 【fail-open 语义】（见 app/jobs/reconciler.py：任何一步拿不准就整轮跳过）
    #   - list_jobs 任一状态（running / cancel_requested）抛错、返回非 list、或达到契约
    #     上限 100（无法证明已拿全）→ 整轮跳过，0 kill；
    #   - 容器清单获取失败 → 整轮跳过，0 kill；
    #   - 单个 kill 失败/异常 → 只计 errors 并 WARN，不重试、不向上抛；
    #   - 对账异常一律不阻断 claim loop（启动对账炸了也不影响接单）。
    #
    # 【最坏情况与现有防线】最坏是「Java 返回 200 但 active 集合不完整」（清库、切库、
    #   回滚到旧快照、多环境串库）——此时所有 managed 容器都被判失主并 kill。现有防线：
    #   (a) 默认关闭 + 开启需人工决策；(b) 两状态取并集而非单状态；
    #   (c) 达到上限即跳过，宁可漏杀不可误杀；(d) 只处理 label + ``verbot-`` 名称 +
    #   合法 UUID job_id 三者同时成立的容器；(e) 每轮只 kill 一次同名容器；
    #   (f) 全程只记 WARN/ERROR 日志与计数，不改 Java 状态，误杀可凭日志人工复盘。
    #   仍然存在的风险：Java 返回「合法但缺失」的 active 列表时无处可挡 —— 这是开启
    #   对账必须接受的残余风险，不作为默认行为。
    harness_reconcile_enabled: bool = False
    # 0 = 仅 Manager 启动时对账一次；>0 = 额外按该间隔周期对账（秒，推荐 300）。
    harness_reconcile_interval_seconds: int = 0

    # ---------- L1 沙箱：文件与限流（D32） ----------
    file_read_max_mb: int = 100          # 单文件上限，ADR D28
    file_read_max_chars: int = 20000     # 文本截断阈值，超出置 truncated=True
    file_type_blocklist: str = ".exe,.bat,.ps1,.cmd,.com,.scr"   # 逗号分隔；解析见 file_type_blocklist_set
    tool_rate_limit_per_min: int = 60    # 每 Agent 每分钟工具调用上限
    # R-01 工具执行超时（秒，JSON 覆盖）：默认 read 30 / write 60 / web 30 / office 60 /
    # mcp 60 / exec 120；键可用工具名（如 file_read）或类别名（如 web），值为 0 表示
    # 关闭该键对应超时。未登记工具（如 delegate）默认不设超时，需要时显式配置。
    tool_timeout_seconds: str = ""
    sandbox_temp_dirname: str = "verbot" # %TEMP% 下的子目录名，见安全沙箱设计 §3.1 根 #2

    # ---------- P1 ReAct 轮次优化 ----------
    # 开启：互不依赖的只读工具可同轮批量；写/执行/审批仍严格串行。
    # 关闭：恢复旧行为（提示词要求每次只做一个动作），用于回滚/AB。
    react_parallel_readonly_enabled: bool = True
    # 同工具+同参数已成功时，只读工具不再重复执行；写/执行后清空，避免读到旧文件。
    react_readonly_result_cache_enabled: bool = True
    # 单任务只读工具调用上限（file_read/file_search/grep/code_search/office_read 等）：
    # 防止模型遍历整个工作区导致步数与 token 失控；达到上限后跳过后续只读调用并强制汇总。
    # 0 = 关闭限制（旧行为）。
    react_max_readonly_calls_per_task: int = 12

    # ---------- 任务级并发与墙钟（2026-12-16，P1-3） ----------
    # 同时执行的任务数上限。每个任务最多 20 轮 LLM，无闸门时并发提交会线性放大成本；
    # 超出上限的任务在信号量上排队（仍处于 running，心跳照常）。
    agent_max_concurrent_tasks: int = 4
    # 单任务墙钟上限（秒）；0 = 不限制。超时按 error 收口，可调高预算后重试。
    agent_task_timeout_seconds: int = 900

    # ---------- 上下文折叠（P6/C1，CLC-006） ----------
    # 只作用于「喂给模型的这一份」；审计侧（trace / task_steps）不受影响。
    tool_context_fold_enabled: bool = True
    # 单条 ToolMessage 的字符上限；超限按头 60% / 尾 40% 保留，中段省略并如实标注
    tool_context_max_chars: int = 4000
    # ReAct 循环内 messages 的总字符水位；超限从最旧的 ToolMessage 起滑出（AI/user 不动）
    react_context_max_chars: int = 60000

    # ---------- W3.3 / W8.4 上下文压缩（默认关闭） ----------
    # 模型调用前把**更早**的 assistant/tool 正文换成确定性摘要行（角色/工具名/状态/原长度）。
    # 与上面的折叠/滑出不是同一层：折叠限单条、滑出只碰 ToolMessage 且水位很高；这里按
    # trigger_tokens（真实 Qwen tokenizer 计量）整体水位裁剪，system（含记忆召回段与硬规则）、
    # user（当前任务目标/约束）与最近 keep_recent 条一律不动，工具调用配对不拆。
    # 【默认 false】——关闭时 orchestrator 零导入/零遍历/零事件，行为与今天完全一致。
    # 非法值（过小/过大/目标 ≥ 触发）由 app.context.compression.CompressionConfig.clamped()
    # 回落到安全默认，不会让任务失败。
    context_compression_enabled: bool = False
    # 真实 token 水位（Qwen tokenizer）：超过即压缩；默认 30k/15k 与旧 chars/4
    # 口径（120k/60k 字符）等效意图一致，但中文按真实 token 计数，避免低估超限。
    context_compression_trigger_tokens: int = 30000
    # 压缩目标（必须小于触发水位）；降到该水位以下即停止，尽量少丢历史。
    context_compression_target_tokens: int = 15000
    # 旧字符水位（deprecated，仅兼容旧 .env；token 字段为默认且此处非默认时按 chars//4 换算）。
    context_compression_trigger_chars: int = 120000
    context_compression_target_chars: int = 60000
    # 保留最近 N 条原文（含工具调用配对扩展）；0 = 不保留（仍不碰 system/user）。
    context_compression_keep_recent: int = 8

    # ---------- CLC-R1 / R1-B：工具账本水合（W1 集成，02 §4.2/§8） ----------
    # 开启后注册只读工具 ``tool_result_read``，并把折叠/滑出/压缩脚注改为按账本坐标
    # 取回原文（`context_ledger_hydration_enabled=true`）。关闭时工具不注册、脚注文案
    # 回退到「重新调用工具」，但**坐标仍保留**（安全修复不回退）。
    context_ledger_hydration_enabled: bool = True
    #: 每个 run 的账本读取预算（工具包装层的权威计数；工具内另有兜底）。
    context_ledger_max_reads_per_run: int = 8

    # ---------- CLC-R1 / R1-B：上下文负债计量（CLC-DEBT-V1，02 §6） ----------
    # 折叠/滑出/压缩产生 L，成功水合产生 R；D 只做保守估算，不冒充 provider token。
    context_debt_enabled: bool = True
    context_debt_warn_ratio: float = 0.60
    context_debt_repay_ratio: float = 0.25
    context_debt_hint_min_steps: int = 3
    context_debt_hint_cooldown_steps: int = 3
    context_debt_max_refs_per_hint: int = 3
    #: 补账提示模式：``off`` / ``shadow``（默认：只计量与记录）/ ``inject``（注入短提示）。
    #: 02 §8 第三阶段要求「先只记录，不注入提示」，因此默认 shadow，不改变 prompt。
    context_debt_hint_mode: Literal["off", "shadow", "inject"] = "shadow"
    #: open_omissions 上限（超出按最旧淘汰并保留聚合计数）。
    context_debt_max_omissions: int = 32

    # ---------- CLC-R1 / R1-C：上下文配方与交接（03 §3.4/§6） ----------
    # 只记录 manifest/recipe hash，不重排、不改写 prompt 文本。
    context_recipe_enabled: bool = True
    context_manifest_max_bytes: int = 32768
    #: Handoff 生产/消费首版默认关闭，Gate 通过后开启（03 §6）。
    context_handoff_enabled: bool = False
    context_handoff_max_bytes: int = 16384

    # ---------- CLC-R1 / R1-D：Context Lint（04 §3.2） ----------
    # 只读、默认 shadow；block 仅对白名单 P0/P1 码生效，且发生在 LLM 调用前。
    context_lint_mode: Literal["off", "shadow", "warn", "block"] = "shadow"
    context_lint_block_codes: str = "CLC-005,CLC-016"
    context_lint_warn_ratio: float = 0.60

    # ---------- 工具结果账本（P6/A1，CLC「压缩即负债、负债可偿还」） ----------
    # 折叠/滑出丢掉的那一份必须有地方查回来，否则 C1 的折叠就是不可偿还的负债。
    # Python 不直连业务表（ADR 边界铁律 1），原文经
    # POST /api/v1/callback/tasks/{task_id}/tool-results 由 Java 写入 tool_result_events。
    tool_ledger_enabled: bool = True
    # 入账门槛（字符）：**与 _evict_stale_tool_messages 的 200 字符下限对齐**——
    # 短于它的正文既不会被折叠（阈值 4000）也不会被滑出（evict 跳过 ≤200 的行），
    # 入账只是徒增体积；长于它才存在「被压掉」的负债，才需要偿还坐标。
    tool_ledger_min_chars: int = 200

    # ---------- C3-P2 工具执行账本 / 只读瞬态重试（默认关闭） ----------
    # 与上面的「工具结果原文归档」不是同一功能：这里写 Java ``tool_executions``
    # （幂等键 + attempt + 终态），失败只 WARN，不改变工具结果；关闭时零 HTTP。
    # 环境变量 ``TOOL_EXEC_LEDGER_ENABLED``（Java 侧同名同义）。
    tool_exec_ledger_enabled: bool = False
    # 只读工具（side_effect=none 且 retry_mode=transient）遇到瞬态错误（429/503/
    # 连接未建立）时按 C3-R 策略重试，最多 3 次 attempt、full jitter；
    # exec / delegate / MCP / 写 / unknown 永不自动重试。默认关闭。
    tool_readonly_retry_enabled: bool = False

    # ---------- LLM/HTTP 网络重试（2026-12-13） ----------
    # 只重试传输层瞬态错误（连接/超时/DNS/429/5xx），指数退避 + 抖动；
    # 401/403/400/404/422、TLS/代理与未知异常不重试。
    # 双上限：次数 + 总耗时；SDK 级 max_retries 已设为 0，避免叠加。
    llm_network_retry_enabled: bool = True
    llm_retry_max_attempts: int = 10
    llm_retry_max_elapsed_seconds: float = 300.0
    llm_retry_base_delay_seconds: float = 2.0
    llm_retry_max_delay_seconds: float = 30.0
    llm_retry_jitter_ratio: float = 0.3
    llm_retry_rate_limit_attempts: int = 5

    # ---------- L1 沙箱：出站请求校验（D32 / D37，SSRF 防护） ----------
    web_scrape_allowed_domains: str = ""     # 逗号/换行分隔；空表示拒绝全部出站抓取
    web_scrape_allowed_ports: str = "80,443" # 对齐 ADR D27
    web_scrape_max_response_mb: int = 10
    web_scrape_timeout_connect: float = 5.0
    web_scrape_timeout_read: float = 15.0

    # ---------- 语音上传（D31） ----------
    voice_upload_max_mb: int = 5
    voice_upload_max_seconds: int = 60

    # ---------- 全局唤醒回落（页面没打开时把指令交给 Java 建任务） ----------
    # 三要件 = URL + USER_ID + AGENT_ID，缺一即视为**未启用**：只记 warning，不伪造成功。
    # 端点固定为 <VERBOT_WAKE_FALLBACK_URL>/api/v1/callback/wake（契约 B，X-Internal-Key 内部通道）。
    verbot_wake_fallback_url: str = ""
    verbot_wake_user_id: int = 0
    verbot_wake_agent_id: int = 0
    #: 可选：兜底建任务使用的工作区路径；留空表示不指定
    verbot_wake_workspace: str = ""
    #: 唤醒模式：asr_fallback（流式 ASR + 关键词，默认回退通道）/ local_kws（本地 sherpa-onnx KWS）/ disabled
    verbot_wake_mode: str = "asr_fallback"
    #: 本地 KWS 模型目录（含 encoder/decoder/joiner onnx 与 tokens.txt）或配置文件路径
    verbot_wake_local_model: str = ""
    #: 本地 KWS 关键词文件（默认取模型目录 keywords.txt）
    verbot_wake_keywords_file: str = ""
    #: 本地 KWS 自定义关键词得分（留空用模型默认）
    verbot_wake_keywords_score: str = ""
    #: sherpa-onnx 解压目录（免 pip 安装到全局环境）；默认仓库 .run/kws-vendor
    verbot_wake_kws_vendor: str = ""
    #: 全局麦克风入口是否先过本地 VAD（静音不上行云端 ASR）
    verbot_wake_require_vad: bool = True

    # ---------- 语音双通道：本地通道地址（D40） ----------
    # 本地语音通道 = SenseVoice-Small 独立 HTTP 服务（OpenAI 兼容 POST /v1/audio/transcriptions）。
    # 留空表示本地通道未配置（T2 应给出明确的不可用错误，而非静默失败）。
    # 端口由 G0-7 实测后写入 .env；注意 6380/8002（Redis Stack）、3307（本机 MySQL 容器映射）、
    # 8000/8082/5175（本项目服务）均已被占用，不得与之冲突；8080 为其他项目 gateway，也不得占用。
    asr_local_base_url: str = ""

    # ---------- 本地 Effect 队列（P5/V4，T0-4 豁免项） ----------
    # 运行时状态库，只存 callback/notify/resume 三类业务 JSON；
    # **禁止**写入 API Key、agent_config 或任何密钥。默认落在已 gitignore 的 data/ 下。
    effects_db_path: str = Field(
        default="data/effects.sqlite",
        validation_alias=AliasChoices("VERBOT_EFFECTS_DB", "EFFECTS_DB_PATH"),
    )

    # ---------- H3-03 Effect resume（默认关闭） ----------
    # 开启后，waiting_input 恢复重挂先落 ``resume:{recovery_id}`` Effect 再执行：
    # 进程在 graph_started 之前崩溃可安全重放；之后崩溃一律不自动重放（防重复发卡/
    # 重复续跑）。关闭时保持 H3-02 直连语义。
    effect_resume_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VERBOT_EFFECT_RESUME_ENABLED", "EFFECT_RESUME_ENABLED"
        ),
    )

    # ---------- Autonomy Kernel 总开关（K-A12，默认关闭） ----------
    # 与 Java ``verbot.autonomy.enabled`` 对齐：关闭时内部 inbox/outbox 端点返回
    # 503 AUTONOMY_DISABLED，Python outbox 投递器也不启动。
    autonomy_enabled: bool = False

    # ---------- 主动提醒（本地低打扰闭环） ----------
    # 任务结束后写“现状/问题/建议”小结，并在 18~48 分钟后安排一次回顾；
    # 任务类提醒优先送 DayMind 灵动岛，关怀类提醒走 Verbot TTS。
    proactive_enabled: bool = True
    #: K-A12：任务回顾先写 Java ``agent_outbox``，由投递器发送（默认 false = 旧直发路径）。
    proactive_use_outbox: bool = False
    proactive_poll_seconds: int = 30
    proactive_state_path: str = Field(
        default="data/proactive/state.json",
        validation_alias=AliasChoices("VERBOT_PROACTIVE_STATE", "PROACTIVE_STATE_PATH"),
    )
    proactive_notes_dir: str = Field(
        default="data/proactive/notes",
        validation_alias=AliasChoices("VERBOT_PROACTIVE_NOTES_DIR", "PROACTIVE_NOTES_DIR"),
    )
    proactive_reminder_min_minutes: int = 18
    proactive_reminder_max_minutes: int = 48
    proactive_care_after_minutes: int = 60
    proactive_care_cooldown_minutes: int = 60
    proactive_max_note_entries: int = 20

    # ---------- DayMind 到期事件 → Autonomy Inbox（默认关闭） ----------
    daymind_inbox_enabled: bool = False
    daymind_inbox_user_id: int = 0
    daymind_inbox_goal_id: int = 0
    daymind_inbox_agent_id: int = 0
    daymind_inbox_poll_seconds: int = 60
    daymind_inbox_lookback_minutes: int = 10
    daymind_inbox_window_minutes: int = 5
    daymind_inbox_grace_minutes: int = 10
    daymind_inbox_state_path: str = Field(
        default="data/proactive/daymind-inbox.json",
        validation_alias=AliasChoices("VERBOT_DAYMIND_INBOX_STATE", "DAYMIND_INBOX_STATE_PATH"),
    )

    # ---------- DayMind CRUD ChangeLog/Webhook（P2-02，默认关闭） ----------
    # 接收 DayMind 推送的 create/update/delete/reschedule 事件，按 event_id 去重后
    # 无损入队 Autonomy Inbox；失败不写 seen（下次可重放）。
    daymind_changes_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "VERBOT_DAYMIND_CHANGES_ENABLED", "DAYMIND_CHANGES_ENABLED"
        ),
    )
    daymind_changes_state_path: str = Field(
        default="data/proactive/daymind-changes.json",
        validation_alias=AliasChoices(
            "VERBOT_DAYMIND_CHANGES_STATE", "DAYMIND_CHANGES_STATE_PATH"
        ),
    )

    # ---------- 日志（回调 Java 时遮蔽密钥用） ----------
    log_level: str = "INFO"

    # ---------- 崩溃上报 / 远程可观测性（2026-12-21） ----------
    # 本地脱敏 JSON 崩溃包默认写到 <repo>/.run/crash；配置 CRASH_REPORT_URL 时异步上报（默认关闭）。
    crash_report_dir: str = Field(
        default="",
        validation_alias=AliasChoices(
            "VERBOT_CRASH_REPORT_DIR", "CRASH_REPORT_DIR", "crash_report_dir"
        ),
    )
    crash_report_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "VERBOT_CRASH_REPORT_URL", "CRASH_REPORT_URL", "crash_report_url"
        ),
    )
    crash_report_token: SecretStr = SecretStr("")
    crash_report_timeout_seconds: float = 3.0
    crash_report_max_files: int = 100

    # ---------- 2 象限记忆（D33 / T24） ----------
    # 私有**长期**记忆的 LLM 自动提取（``memory.extract_and_store_memories``）。
    # 【默认 false】—— 提取是**每轮额外一次 LLM 调用**，T24 上报条件明确把
    #   「记忆提取的 LLM 成本超预期」列为需上报项，故不默认开启、不静默增加成本。
    #   置 true 后：任务收尾（persist_node）会把本轮 user/assistant 交给 LLM 抽取
    #   偏好类记忆并直连写入 ``agent_memories``；任何失败均 fail-soft，不影响任务。
    memory_extraction_enabled: bool = False

    # ---------- K2-MEMORY 记忆召回注入（AA-13 / AA-16，默认关闭） ----------
    # 任务开始（intent 后、plan 前）召回私有 top-k + 共享 top-k 长期记忆，
    # 去重/排序/截断后注入 system prompt（标注 private/shared 与 memory_id），
    # 并上报 ``memory_recalled``（payload 只有条数/耗时/来源，不含正文）。
    # 【默认 false】—— 关闭时零调用、零事件；开启后失败/空/无 key 均 fail-soft，
    # 不阻断任务（Chroma/百炼 key 不可用只记 debug）。
    memory_recall_enabled: bool = False
    memory_recall_top_k: int = 5
    memory_recall_shared_top_k: int = 3
    memory_recall_max_chars: int = 1500

    # ---------- 学习与适应（LA-1 ~ LA-3；docs/06-learning-adaptation-design.md） ----------
    # 【默认全部关闭/shadow】D-LA-08：与 capability-status.md 约定一致；不纳入演示基线。
    # 终态信号采集与效用回写总开关；关闭时零调用零事件。
    learning_feedback_enabled: bool = False
    # 效用重排模式：off | shadow | enforce；仅 learning_feedback_enabled 且召回开启时有效。
    memory_utility_rerank_mode: Literal["off", "shadow", "enforce"] = "shadow"
    # 重排强度 λ_util（§6.2 初始值 0.25）。
    memory_utility_lambda: float = 0.25
    # 分桶灰度比例：sha256(str(task_id)) % 100 < percent 的任务分配 utility 变体（默认 100）。
    memory_utility_rollout_percent: int = 100
    # 信号权重覆盖（JSON 对象，如 {"task_failed": -0.04}；仅接受 |δ| ≤ 0.3）。
    learning_signal_delta_overrides: str = ""
    # 混合检索开关（LA-2 / LA-07）：关闭时沿用纯向量基线。
    memory_fts_enabled: bool = False
    memory_hybrid_mode: Literal["off", "shadow", "enforce"] = "shadow"
    # LA-13（可选图谱，默认 off）：memory_relations 1 跳扩展作为 RRF 第 3 路（w_rel=0.5）
    memory_relations_enabled: bool = False
    memory_relations_route_weight: float = 0.5
    memory_relations_top_k: int = 20
    # 终态 Reflect（LA-2 / LA-08）：每任务最多 1 次额外 LLM 调用。
    reflection_enabled: bool = False
    reflection_max_lessons: int = 3
    reflection_daily_cap: int = 200
    # LA-14：Reflect next_actions → Autonomy Inbox 提案（默认 off；另受 Java 开关与 agent_policies 约束）
    reflection_autonomy_proposals_enabled: bool = False
    reflection_autonomy_proposal_max_actions: int = 3
    # 技能草案产出与审核流（LA-3 / LA-12）。
    skill_draft_enabled: bool = False
    # 指标聚合端点与采集器（LA-2 / LA-10）。
    eval_metrics_enabled: bool = False

    # ---------------- 操作许可（高风险工具单步确认） ----------------
    # 【默认开启】shell_exec / code_exec 能在真机执行任意命令，
    #   没有事前确认等于把 rm -rf 的权限直接交给模型。
    tool_permission_enabled: bool = True

    # ---------- AG Wave A（R-03：默认 enforce；可用环境变量回滚 shadow） ----------
    # 权限策略（AG-3）：模式 + 默认工具能力；开启后只收紧，不替代 sandbox_guard。
    # 2026-11-28 起默认 ``enforce``：真实任务已验证只读/写 allow、敏感 .env 走 policy ask；
    # 需要观察/回滚时显式设置 ``AG_PERMISSION_ENFORCE_MODE=shadow``（只记录不拦截）。
    # delegate/团队通道（``require=True``）始终强制，不受 shadow 影响。
    ag_permission_enabled: bool = True
    ag_permission_enforce_mode: Literal["shadow", "enforce"] = "enforce"
    ag_permission_mode: str = "workspace_write"
    # 工作区文件快照（AG-4）：默认写到 <output>/.verbot/snapshots；只覆盖 file_write。
    ag_snapshot_enabled: bool = False
    ag_snapshot_root: str = ""
    # MCP 运行时（AG-5）：库已就绪；无 server 配置时不启用，避免空转。
    ag_mcp_enabled: bool = False
    # MCP server 清单（WB-2b）：JSON 数组，每项
    # {name, transport: "stdio"|"http", command?, args?, env?, url?, allowed_tools?}。
    # **不落任何密钥**：`env` 的每个值只能是**系统环境变量名**（运行期由进程环境解析），
    # 例如 {"GITHUB_TOKEN": "GITHUB_TOKEN"}；写明文值会被拒绝并告警。
    # 留空 = 无 server：即使 ag_mcp_enabled=true 也不空转（运行期 WARN 说明）。
    ag_mcp_servers_json: str = ""
    # 上下文工程（AG-2）：Rules/AGENTS.md + 工作区索引注入；默认关闭。
    ag_context_enabled: bool = False
    ag_context_budget_chars: int = 12000
    ag_context_max_files: int = 2000
    ag_context_max_file_bytes: int = 262144
    ag_context_user_rules_path: str = ""
    # ---------- AG Stage B（WB-8 delegate；默认关闭，关闭时工具目录/行为零差异） ----------
    # manager-as-tools `delegate` 工具：父 Agent 经 Java internal 端点建**一个**子 run，
    # 用现有单子任务 worker 同步执行并返回 D4 摘要/引用。关闭时等价当前 supervisor。
    ag_subagent_delegate_enabled: bool = False
    # 子 run 上下文隔离（D3，仅 delegate 子 run 生效）：不写父会话消息 / 通知 / TTS /
    # 短期记忆；旧 supervisor 路径不受影响（worker 默认 False）。
    ag_subagent_context_isolation: bool = True
    # ---------- AG Stage B（WB-11 worktree 隔离；默认关闭，关闭时与 WB-8 零差异） ----------
    # 写类子 run 的独立 git worktree + branch（D6）：开启后 delegate 才允许 isolation=worktree；
    # 关闭时请求 worktree 一律拒绝（不静默降级为共享工作区）。
    ag_subagent_worktree_enabled: bool = False
    # worktree 根目录（additive）。空 = 由 app.workspace.worktrees.default_worktree_root()
    # 解析（%LOCALAPPDATA%/Verbot/worktrees 或 ~/.verbot/worktrees）；不得位于工作区内。
    ag_worktree_root: str = ""
    # ---------- AG Stage C（WB-14 团队方案；默认关闭，关闭时端点返回 team_disabled） ----------
    # 团队 = 父任务 + team_plan_v1（2~4 成员）；本卡只提议/预览/确认（零 DB 表/列），
    # 复用 Stage B 建子任务/run/mandate 路径；团队 runner 归 WB-15。
    ag_team_enabled: bool = False
    #: 等待用户决定的秒数；超时按拒绝处理（安全默认）。
    tool_permission_timeout_seconds: int = 120

    # ---------------- 校验与派生 ----------------

    @field_validator(
        "dashscope_base_url", "java_api_base_url", "verbot_wake_fallback_url", "breeze_tts_base_url"
    )
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("verbot_wake_user_id", "verbot_wake_agent_id", mode="before")
    @classmethod
    def _empty_str_to_zero(cls, v: object) -> object:
        """允许 .env 里留空（空串 → 0 = 未配置），否则 int 字段会让整份配置校验失败。"""
        if isinstance(v, str) and not v.strip():
            return 0
        return v

    @field_validator("sandbox_max_concurrent")
    @classmethod
    def _sandbox_max_concurrent_at_least_one(cls, v: int) -> int:
        """并发上限至少为 1，避免配置成 0 后所有沙箱任务永久排队。"""
        if v < 1:
            raise ValueError("sandbox_max_concurrent 必须 >= 1")
        return v

    @field_validator("sandbox_exec_timeout_seconds", "sandbox_queue_timeout_seconds")
    @classmethod
    def _sandbox_timeouts_non_negative(cls, v: float) -> float:
        """超时不允许为负；0 分别表示「只用 runner 超时」与「排队不限时」。"""
        if v < 0:
            raise ValueError("沙箱超时配置必须 >= 0")
        return v

    @field_validator("context_debt_warn_ratio", "context_debt_repay_ratio", "context_lint_warn_ratio")
    @classmethod
    def _clc_ratio_in_unit_interval(cls, v: float) -> float:
        """负债/告警比例必须落在 [0, 1]；越界直接拒绝启动，避免静默失效。"""
        if not 0.0 <= float(v) <= 1.0:
            raise ValueError("CLC 上下文比例配置必须位于 [0, 1]")
        return float(v)

    @field_validator(
        "context_ledger_max_reads_per_run",
        "context_debt_hint_min_steps",
        "context_debt_hint_cooldown_steps",
        "context_debt_max_refs_per_hint",
        "context_debt_max_omissions",
        "context_manifest_max_bytes",
        "context_handoff_max_bytes",
    )
    @classmethod
    def _clc_positive_int(cls, v: int) -> int:
        """计量/预算类上限必须为正整数：0 会让守卫静默失效。"""
        if int(v) < 1:
            raise ValueError("CLC 上下文预算/计量配置必须 >= 1")
        return int(v)

    @field_validator("context_debt_repay_ratio")
    @classmethod
    def _repay_not_above_warn(cls, v: float, info) -> float:
        """偿还阈值高于告警阈值会让滞回永不重置；直接拒绝。"""
        warn = info.data.get("context_debt_warn_ratio")
        if warn is not None and float(v) > float(warn):
            raise ValueError("context_debt_repay_ratio 不得大于 context_debt_warn_ratio")
        return float(v)

    @model_validator(mode="after")
    def _apply_demo_baseline(self) -> "Settings":
        """``demo_baseline_enabled=true`` 时打开演示基线（显式字段优先）。"""
        if not self.demo_baseline_enabled:
            return self
        explicitly_set = self.model_fields_set
        for flag in DEMO_BASELINE_FLAGS:
            if flag not in explicitly_set:
                object.__setattr__(self, flag, True)
        return self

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
    def crash_report_path(self) -> Path:
        """崩溃包本地目录：默认 <repo>/.run/crash（与日志目录同级）。"""
        raw = (self.crash_report_dir or "").strip()
        if not raw:
            return (AI_PYTHON_DIR.parent / ".run" / "crash").resolve()
        p = Path(raw)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def sandbox_output_path(self) -> Path:
        p = Path(self.sandbox_output_dir)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def resolved_proactive_state_path(self) -> Path:
        p = Path(self.proactive_state_path)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def resolved_proactive_notes_dir(self) -> Path:
        p = Path(self.proactive_notes_dir)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def resolved_daymind_inbox_state_path(self) -> Path:
        p = Path(self.daymind_inbox_state_path)
        return p if p.is_absolute() else (AI_PYTHON_DIR / p).resolve()

    @property
    def resolved_daymind_changes_state_path(self) -> Path:
        p = Path(self.daymind_changes_state_path)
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

    # ---- T0 新增计算属性（均参照 asr_hot_word_list / sandbox_output_path 写法） ----

    @property
    def jwt_algorithm_list(self) -> list[str]:
        """解析 jwt_algorithms，兼容逗号与分号分隔。"""
        raw = self.jwt_algorithms.replace(";", ",")
        return [a.strip() for a in raw.split(",") if a.strip()]

    @property
    def learning_signal_delta_override_map(self) -> dict[str, float]:
        """解析学习信号权重覆盖 JSON；非法/非数值项静默忽略（回退常量表）。"""
        raw = (self.learning_signal_delta_overrides or "").strip()
        if not raw:
            return {}
        try:
            import json

            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        if not isinstance(parsed, dict):
            return {}
        overrides: dict[str, float] = {}
        for key, value in parsed.items():
            if isinstance(value, bool):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if abs(number) <= 0.3:
                overrides[str(key)] = number
        return overrides

    @property
    def file_type_blocklist_set(self) -> frozenset[str]:
        """解析文件类型黑名单：统一小写，并确保每项带前导点。"""
        raw = self.file_type_blocklist.replace(";", ",").replace("，", ",")
        items: list[str] = []
        for token in raw.split(","):
            token = token.strip().lower()
            if not token:
                continue
            if not token.startswith("."):
                token = "." + token
            items.append(token)
        return frozenset(items)

    @property
    def web_scrape_allowed_domain_list(self) -> list[str]:
        """解析出站域名白名单：兼容换行/中英文逗号/分号，去协议前缀与路径，统一小写。"""
        raw = (
            self.web_scrape_allowed_domains.replace(";", "\n")
            .replace("，", "\n")
            .replace(",", "\n")
        )
        domains: list[str] = []
        for token in raw.split("\n"):
            token = token.strip().lower()
            if not token:
                continue
            for prefix in ("https://", "http://", "//"):
                if token.startswith(prefix):
                    token = token[len(prefix):]
                    break
            token = token.split("/", 1)[0].split("?", 1)[0].strip()
            if token:
                domains.append(token)
        return domains

    @property
    def web_scrape_allowed_port_set(self) -> frozenset[int]:
        """解析出站端口白名单，忽略非数字项。"""
        raw = self.web_scrape_allowed_ports.replace(";", ",").replace("，", ",")
        ports: set[int] = set()
        for token in raw.split(","):
            token = token.strip()
            if token.isdigit():
                ports.add(int(token))
        return frozenset(ports)

    @property
    def sandbox_temp_path(self) -> Path:
        """系统临时目录下的沙箱工作子目录（Windows 即 %TEMP%\\<sandbox_temp_dirname>）。

        只返回路径，不创建目录（创建时机由 T1 决定，涉及安全策略）。
        """
        return (Path(tempfile.gettempdir()) / self.sandbox_temp_dirname).resolve()

    @property
    def voice_upload_max_bytes(self) -> int:
        """语音上传大小上限（字节），由 voice_upload_max_mb 换算。"""
        return self.voice_upload_max_mb * 1024 * 1024

    @property
    def asr_uses_local_channel(self) -> bool:
        """D40 双通道判定的唯一入口：仅当 asr_provider == "local" 时走本地通道。"""
        return self.asr_provider == "local"

    @property
    def asr_local_base_url_normalized(self) -> str:
        """规范化本地通道地址（去首尾空白与末尾斜杠）；未配置时返回空串。

        仅做字符串处理，不做任何联网/端口探测，便于与 /v1/audio/transcriptions 拼接。
        """
        raw = (self.asr_local_base_url or "").strip()
        if not raw:
            return ""
        return raw.rstrip("/")

    @property
    def wake_fallback_missing(self) -> list[str]:
        """唤醒回落三要件里缺了哪些（空列表 = 已启用）。"""
        missing: list[str] = []
        if not self.verbot_wake_fallback_url.strip():
            missing.append("VERBOT_WAKE_FALLBACK_URL")
        if self.verbot_wake_user_id <= 0:
            missing.append("VERBOT_WAKE_USER_ID")
        if self.verbot_wake_agent_id <= 0:
            missing.append("VERBOT_WAKE_AGENT_ID")
        return missing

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

    def internal_key_for(self, domain: str) -> str:
        """按域取内部密钥（task / callback）；域密钥未配置时回退主密钥。"""
        if domain == "task":
            domain_key = self.internal_task_key.get_secret_value().strip()
        elif domain == "callback":
            domain_key = self.internal_callback_key.get_secret_value().strip()
        else:
            domain_key = ""
        return domain_key or self.require_internal_key()

    def require_internal_task_key(self) -> str:
        return self.internal_key_for("task")

    def require_internal_callback_key(self) -> str:
        return self.internal_key_for("callback")

    def require_jwt_secret(self) -> str:
        """取用 JWT 签名密钥；未配置时抛出可读错误。

        缺失时【不得】跳过 JWT 签名校验，因此这里直接抛错而不是返回空串。
        """
        secret = self.jwt_secret.get_secret_value()
        if not secret:
            raise RuntimeError(
                "缺少 JWT_SECRET。请设置为系统环境变量后重开终端，"
                "或在 ai-python/.env 中填写。设置方法见 ai-python/.env.example。"
                "缺失时不得跳过 JWT 签名校验。"
            )
        return secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例。测试时可用 get_settings.cache_clear() 重置。"""
    return Settings()


settings = get_settings()
