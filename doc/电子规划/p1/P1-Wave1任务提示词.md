# P1 Wave 1 · 六份可直接投喂的任务提示词

| 项目 | 内容 |
|---|---|
| 版本 | v1.1 |
| 制定日期 | 2026-10-01 |
| 最近更新 | 2026-10-01（据 ADR **v1.7 / D40** 更新 T0（新增 `asr_local_base_url` + 双通道语义）与 T2（本地通道改为 **SenseVoice-Small 独立服务**）；因 `config.py` 与 `asr.py` 既有取值不变，**未新增卡**，仍为 6 张。T2 补记：本地服务响应取 `text` 字段、须清理 `<|...|>` 标签、模型 `iic/SenseVoiceSmall`） |
| 效力等级 | **L2**（P1 阶段派工附件） |
| 覆盖范围 | **T0（前置）+ Wave 1 的 T1-T5**，共 6 张任务卡 |
| 上游依据 | `架构决策记录.md` **v1.7**（D1-D40）、`P1落地设计.md` v1.1、`安全沙箱设计.md` v2.0、`多Agent执行计划.md` v2.1 |
| 前置条件 | **Gate 0 七项出口条件全绿**（见 `Gate0任务提示词.md` 附录 A 的 30 项，含 **G0-7 本地语音通道部署**） |

---

## 使用说明

### 为什么多了一张 T0

《多 Agent 执行计划》第三章的 Wave 1 原本是 T1-T5 五张卡。在按真实代码逐行核对
`app/core/config.py` 之后发现：**T1、T2、T3 三张卡都需要 `config.py` 里目前不存在的配置项**
（限流阈值、文件大小上限、域名白名单、JWT 密钥、语音上传上限），而 `config.py` 属
《多 Agent 执行计划》§1.3 的**禁止改动区**。

如果直接并行派发 T1-T3，三个智能体会各自去改同一个受保护文件，必然冲突。
因此新增 **T0：受控扩展 `config.py`**，串行执行在 T1-T5 之前，一次把所有新增配置项做完。

T0 顺带解决三个读代码才发现的问题（详见该卡）：
- `asr_fallback_enabled` 默认值是 `True`，与 ADR **D20/D40「默认关闭」相反**；
- `tts_provider` 仍保留已废弃的 `"edge"` 选项；
- **【v1.1 新增】ADR D40 把语音改为双通道后，`config.py` 缺 `asr_local_base_url`**
  （本地 SenseVoice-Small 独立服务的地址）。它必须在 T0 补齐，否则 T2 无配置可用。
  同时 `asr_fallback_device` / `asr_fallback_model_size` 的语义已变（见该卡），
  **只改注释、不改类型与默认值**，以保持受保护文件的兼容性。

### 派发规则

1. **T0 必须先完成并合并**，然后 T1-T5 才可并行（五张卡的可写路径互不重叠，见附录 B）。
2. 每段提示词自包含，可整段复制投喂。
3. **【上报条件】是硬约束**：命中任一条必须停下，不得自行决定。
4. 每张卡完成后产出执行报告到 `doc/电子规划/p1/wave1-报告/`。
5. Wave 1 出口门禁见附录 C；全绿后才派发 Wave 2（T6-T9）。

### 五张卡的共同上下文（每张卡里都已重复，无需额外补充）

- 统一响应体 `{code, message, data}`；分页 `{records, total, page, size}`
- 错误码**已冻结且跨语言共用**（13 个），**不得新增码值**，新场景复用现有码 + 靠
  `http_status` 与 `message` 区分（完整映射见 `P1落地设计.md` §9.1-§9.2）
- 命名一律 snake_case（JSON 字段 / Redis 键 / 表列 / 路径单词段）；多词路径段用 kebab-case（D39）
- **不留假实现**：未实现的能力抛 `NotImplementedYetError` 或返回 501，
  禁止用静音音频、空列表、伪造成功冒充结果
- 三条边界铁律（ADR §5）：业务表只有 Java 能写；Python 仅对 `agent_memories`、
  `memory_vectors` 直连；实时链路不绕 Java；Java 不做 AI 判断，Python 不做身份认证

---

## T0 · 受控扩展配置层（前置，串行）

````markdown
【任务编号】T0
【智能体角色】AG-PY-CORE（Python 核心）
【驱动者】成员 A
【特别授权】本任务获得修改【受保护文件】ai-python/app/core/config.py 的受限授权，
            授权范围严格限定为下方【动作】列出的增量项。授权来源：
            doc/多Agent执行计划.md §1.3（禁止改动区可由 AG-ARCH 批准）+ P1落地设计 §10.1

【任务目标】
一次性把 Wave 1 三张卡（T1 工具与沙箱、T2 语音、T3 意图）都需要、但 config.py 里
目前不存在的配置项补齐，并修正两个与 ADR 冲突的既有默认值。
必须先于 T1-T5 完成并合并——否则三个智能体会同时去改这个受保护文件，必然冲突。

【权威依据】
1. doc/电子规划/p1/P1落地设计.md —— §10.1（需要新增的配置项及其用途）、
   **§10.0（D40 双通道语音的配置项语义）**、§10.2（asr_fallback_enabled 冲突，含 D40 语义修正）、
   §10.3（asr_streaming_url 依赖 G0-5 结论）、§10.4（tts_provider 残留）、
   **§10.5（本地语音通道对接约定）**、§3.2（语音上传上限）、§3.3（ASR 双通道）、
   §4.2（文件读取上限与截断）、§4.7（出站域名白名单）、§6.3（JWT 签名校验）、§9.2（错误码映射）
2. doc/架构决策记录.md v1.7 —— D9/D10/D18/D19/D20/**D40**/D28/D32/D37、§6 Redis 键规范、§7 命名规范
3. doc/安全沙箱设计.md v2.0 —— §3.1 三处白名单根、§3.3 出站校验、§3.4 工具门禁
4. ai-python/app/core/config.py 现有 192 行（【先完整读一遍再动手】）
5. ai-python/.env.example（需同步补占位）

【已核实的事实，直接采用】
config.py 现有字段（不得改名、不得改类型、不得改默认值，除下方明确列出的两项）：
- 百炼：dashscope_api_key(SecretStr)、dashscope_base_url、bailian_workspace_id、
  bailian_model="qwen3.8-flash"、bailian_model_reasoning="qwen3.8-max"、
  bailian_model_vision="qwen3.8-max"、bailian_enable_thinking=False
- 本地兜底：local_llm_enabled=False、local_llm_base_url、local_llm_model
- 向量化：bailian_embedding_enabled=False、bailian_embedding_model
- MySQL：mysql_host/port/database/user/password(SecretStr)
- Redis：redis_host/redis_port/redis_db
- 向量库：chroma_persist_dir="./data/chroma"
- 服务自身：service_host、service_port=8000、java_api_base_url、internal_key(SecretStr)
- ASR（**逐项核对过类型，不得改动**）：asr_provider(`Literal["bailian_streaming","local"]="bailian_streaming"`)、
  asr_streaming_url、asr_model、asr_language="zh"、asr_enable_itn=True、
  asr_hot_words、asr_context_prompt、asr_fallback_enabled=True、
  asr_fallback_model_size="base"、asr_fallback_device(`Literal["cpu","cuda"]="cpu"`)
  【**缺** asr_local_base_url：D40 新增，本地语音通道地址，本任务补齐】
  【注意】`asr_provider` 的取值 **不得新增、不得重命名**：`"bailian_streaming"` 就是
  D40 所说的「云端通道」，`"local"` 是「本地通道」；`asr.py` 的分派是
  `== "local"` 走本地、否则走云端，**改取值会连带破坏受保护文件 `asr.py` 与既有 `.env`**。
- TTS：tts_provider、bailian_tts_model、bailian_tts_voice、bailian_tts_format="mp3"、
  bailian_tts_sample_rate=24000、bailian_tts_instruction、tts_voice
- 沙箱：sandbox_enabled=False、sandbox_output_dir="../output"
- 日志：log_level="INFO"
- 计算属性：resolved_dashscope_base_url（做 {WorkspaceId} 替换）、chroma_path、
  sandbox_output_path、asr_hot_word_list、mysql_url
- 方法：require_dashscope_key()、require_internal_key()
- 模块级：AI_PYTHON_DIR、ENV_FILE、get_settings()（lru_cache 单例）、settings

config.py 已有的良好约定，新增字段必须遵循：
- 密钥类一律用 SecretStr（日志/repr/异常中自动显示 **********）
- 启动时不强制校验密钥，真正调用时用 require_* 方法校验
- 相对路径统一基于 AI_PYTHON_DIR 解析（见 chroma_path / sandbox_output_path 的写法）
- 系统环境变量优先级高于 .env（pydantic-settings 的既有行为，不要改）
- model_config 里 extra="ignore"、case_sensitive=False

【可写路径】
- ai-python/app/core/config.py（【仅限】下方【动作】列出的增量与两处默认值修正）
- ai-python/.env.example（补新变量的占位说明，【不写真实值】）
- ai-python/tests/test_config.py（新建，为新增配置项写单测）
- doc/电子规划/p1/wave1-报告/T0-报告.md（新建）

【禁止改动】
- 不得修改任何既有字段的【名称】【类型】【默认值】，除下方【动作】第 2、3 步明确列出的两项
- 【D40 特别约束】**不得把 `asr_provider` 的 Literal 取值 `"bailian_streaming"` 改成
  `"cloud"` 或任何其它值**。D40 文中的「cloud」只是叙述用语，代码取值必须保持不变——
  改了会连带破坏受保护文件 `asr.py` 的分派逻辑与既有 `.env` 文件
- 【D40 特别约束】`asr_fallback_model_size` / `asr_fallback_device` 的**类型与默认值不得改动**，
  本任务只允许**加/改注释**说明其语义已随 D40 变化（前者仅兼容保留、后者作用于独立服务的部署设备）
- 不得修改 AI_PYTHON_DIR / ENV_FILE / model_config / get_settings() / settings 的定义方式
- 不得修改 resolved_dashscope_base_url、chroma_path、sandbox_output_path、
  asr_hot_word_list、mysql_url 这五个既有计算属性的实现
- 不得修改 require_dashscope_key()、require_internal_key() 的行为
- 不得改动 ai-python/app/ 下 config.py 之外的任何文件
  （llm.py 也是受保护文件，本任务不涉及）
- 不得改动 environment.yml（那是 G0-6 的范围）
- 不得改动 contracts/**（那是 AG-ARCH 的范围）
- 【绝对禁止】把任何真实密钥、授权码写入 config.py 的默认值或 .env.example
- 不得在本任务里改 asr_streaming_url 的默认值（依赖 G0-5 结论，见【动作】第 5 步）

【已知陷阱】
1. 这是受保护文件，改动的正当性来自"只做增量"。任何一处对既有字段的修改
   （除了明确授权的两处默认值）都属于越权，会被 review 打回。
2. asr_fallback_enabled 从 True 改为 False 是【修正与 ADR D20/D40 的冲突】，不是偏好问题。
   ADR D20、**D40**、§13 风险表都写明该开关"**默认关闭**"，
   理由是"平时不做无谓的失败重试、不拖慢主链路"。
   改的时候要在字段旁加注释，**按 D40 的新语义**写（主通道失败切另一条通道），
   不要再写 faster-whisper。
3. 新增的域名白名单字段要做【解析属性】，参照现有 asr_hot_word_list 的写法
   （它兼容换行、中英文逗号、分号分隔）。域名白名单同样应该容忍这些分隔符，
   因为运维手写 .env 时很容易用中文逗号。
4. 路径类配置要参照 sandbox_output_path 的写法：相对路径基于 AI_PYTHON_DIR 解析，
   否则从不同目录启动服务会得到不同结果。
5. jwt_secret 必须是 SecretStr，且要配一个 require_jwt_secret() 方法
   （参照 require_dashscope_key 的风格：未配置时抛可读的 RuntimeError，
   而不是让调用方拿到空字符串后静默跳过校验）。
   【这一点很重要】：WS 与 voice 接口的签名校验（T2、以及 Wave 2 的 T7）依赖它，
   如果密钥缺失时静默放行，等于没有校验。
6. 新增字段要加进 asr_config_snapshot() / sandbox_config_snapshot() 之类的快照函数吗？
   【不要】。sandbox_config_snapshot() 在 app/safety/sandbox_guard.py 里，
   那属 AG-PY-TOOL 的所有权范围（T1 负责）。本任务只改 config.py。
   在报告里提示 T1 需要更新该快照函数即可。
7. .env.example 里新增的变量要写清楚：用途、默认值、是否必填、以及"不要填真实密钥"的提醒。
   参照文件里已有条目的行文风格。
8. 【D40 新增】**`asr_local_base_url` 的默认值必须留空字符串 `""`**，不要猜一个端口写死。
   原因：本地语音通道的端口由 **G0-7 实测后**决定并回填 `.env.example`，
   而这个端口**有明确的禁用区**：6379 / 8001 已被 Redis Stack 占用、3306 已被本机 MySQL 占用、
   8000 / 8080 / 5173 已被本项目三个服务占用。猜端口会导致 G0-7 部署时冲突、
   或让 T2 在错误地址上反复重试。
   `.env.example` 里该变量的注释要写明：「**由 G0-7 实测端口后填写，例如
   `http://127.0.0.1:<port>`；留空表示本地通道未配置**」。
9. 【D40 新增】`asr_fallback_enabled` 的语义在 D40 后已从「云端失败→加载 faster-whisper」
   改为「**主通道失败→切到另一条通道**」。第 2 步改默认值时，注释要按新语义写，
   不要再写 faster-whisper——那句话现在已经过时，会被 review 打回。
   同时 `asr_fallback_model_size` 的注释要标明「**D40 后仅兼容保留，新代码不得读取**」，
   `asr_fallback_device` 的注释要标明「**作用于本地独立服务的部署设备**」。

【动作】
1. 完整读 ai-python/app/core/config.py（192 行）与 ai-python/.env.example，
   确认现有字段清单与注释风格。
2. 【修正冲突】把 asr_fallback_enabled 的默认值由 True 改为 False，
   并按 **D40 的新语义**加注释：「依据 ADR D20 + D40：本开关表示**主通道失败时
   是否自动切到另一条通道**（云端主→切本地；本地主→切云端）。默认关闭，
   断网演示或排障时才手动启用，平时不做无谓的失败重试、不拖慢主链路」。
   【不要】再提 faster-whisper——D40 已把本地通道改为独立服务，旧措辞过时。
3. 【清理残留 + 标注语义，只改注释、不改类型与默认值】分三处：
   a) tts_provider 的类型由 Literal["bailian", "edge"] 【保留不动】，
      在注释里标明「edge-tts 分支已废弃（ADR D19 定为百炼 TTS），仅兼容保留，勿在新代码中使用」；
      tts_voice 字段同样【保留】，注释同上。
   b) asr_fallback_model_size 【保留】其 `"base"` 默认值与 `str` 类型，
      注释改为「**D40 后仅兼容保留**：本地通道型号由 G0-7 固定为 SenseVoice-Small，
      本字段不再被新代码读取」。
   c) asr_fallback_device 【保留】其 `Literal["cpu","cuda"]` 类型与 `"cpu"` 默认值，
      注释改为「**D40 后语义变化**：作用于**本地语音独立服务**的部署设备，
      不再是本进程内加载模型的设备」。
4. 【新增字段】在 Settings 类中按现有分组风格插入以下字段，每组前加分隔注释：

   # ---------- JWT（WS 与语音接口的签名校验，P1 起启用） ----------
   jwt_secret: SecretStr = SecretStr("")
   jwt_algorithms: str = "HS256"        # 逗号分隔的允许算法列表，需与 Java 侧一致

   # ---------- L1 沙箱：文件与限流（D32） ----------
   file_read_max_mb: int = 100          # 单文件上限，ADR D28
   file_read_max_chars: int = 20000     # 文本截断阈值，超出置 truncated=True
   file_type_blocklist: str = ".exe,.bat,.ps1,.cmd,.com,.scr"   # 逗号分隔
   tool_rate_limit_per_min: int = 60    # 每 Agent 每分钟工具调用上限
   sandbox_temp_dirname: str = "verbot" # %TEMP% 下的子目录名，见安全沙箱设计 §3.1 根 #2

   # ---------- L1 沙箱：出站请求校验（D32 / D37，SSRF 防护） ----------
   web_scrape_allowed_domains: str = ""     # 逗号/换行分隔；空表示拒绝全部出站抓取
   web_scrape_allowed_ports: str = "80,443" # 对齐 ADR D27
   web_scrape_max_response_mb: int = 10
   web_scrape_timeout_connect: float = 5.0
   web_scrape_timeout_read: float = 15.0

   # ---------- 语音上传（D31） ----------
   voice_upload_max_mb: int = 5
   voice_upload_max_seconds: int = 60

   # ---------- 语音双通道：本地通道地址（D40） ----------
   # 本地语音通道 = SenseVoice-Small 独立 HTTP 服务（OpenAI 兼容 POST /v1/audio/transcriptions）。
   # 留空表示本地通道未配置（T2 应给出明确的不可用错误，而非静默失败）。
   # 端口由 G0-7 实测后写入 .env；注意 6379/8001（Redis Stack）、3306（本机 MySQL）、
   # 8000/8080/5173（本项目服务）均已被占用，不得与之冲突。
   asr_local_base_url: str = ""

5. 【新增计算属性】参照 asr_hot_word_list 与 sandbox_output_path 的写法，补：
   - jwt_algorithm_list -> list[str]：解析 jwt_algorithms
   - file_type_blocklist_set -> frozenset[str]：解析并统一小写、确保带前导点
   - web_scrape_allowed_domain_list -> list[str]：解析域名白名单，
     兼容换行/中英文逗号/分号，统一小写，去掉可能的协议前缀与路径
   - web_scrape_allowed_port_set -> frozenset[int]：解析端口
   - sandbox_temp_path -> Path：返回 系统临时目录 / sandbox_temp_dirname，
     用 tempfile.gettempdir() 取系统临时目录（Windows 下即 %TEMP%），
     解析为绝对路径。【注意】只返回路径，不要在本任务里创建目录
     （创建时机由 T1 决定，因为要不要自动创建涉及安全策略）
   - voice_upload_max_bytes -> int：由 voice_upload_max_mb 换算
   - asr_uses_local_channel -> bool：**D40 双通道判定的唯一入口**，即
     `self.asr_provider == "local"`。在 config.py 里集中定义，避免 `asr.py` 与自检代码
     各处重复写字符串比较、也避免有人误写成 `"cloud"`。
   - asr_local_base_url_normalized -> str：规范化本地通道地址——
     去掉首尾空白与**末尾的 `/`**（便于与 `/v1/audio/transcriptions` 拼接）；
     未配置（空串或仅空白）时返回 `""`。**不做任何联网/端口探测**。
6. 【新增方法】require_jwt_secret() -> str，参照 require_dashscope_key() 的风格：
   未配置时抛出 RuntimeError，消息要可读、指明去 .env 或系统环境变量设置、
   并说明"缺失时不得跳过 JWT 签名校验"。
7. 【暂不处理】asr_streaming_url 的默认值保持不动。
   在报告里写明：该项依赖 G0-5 的实测结论（ADR 记录的地址与百炼官方文档当前示例不一致），
   若 G0-5 确认需要改，则由后续任务处理，并需同时为它补一个 {WorkspaceId} 替换的计算属性
   （现有的 resolved_dashscope_base_url 只处理 dashscope_base_url，不处理 asr_streaming_url）。
8. 更新 ai-python/.env.example：为第 4 步的每个新变量补一行占位与注释说明。
   jwt_secret 的注释必须写明【从环境变量注入，不要填在此文件里】。
9. 新建 ai-python/tests/test_config.py，覆盖：
   - 新增字段的默认值正确（file_read_max_mb=100、tool_rate_limit_per_min=60 等）
   - asr_fallback_enabled 的默认值现在是 False（防止有人改回去，注释写明依据 D20）
   - 四个解析属性能正确处理：中英文逗号混用、换行分隔、分号分隔、前后空格、空字符串
   - file_type_blocklist_set 的元素全部小写且带前导点
   - web_scrape_allowed_domain_list 会去掉协议前缀与路径、统一小写
   - sandbox_temp_path 是绝对路径且以 sandbox_temp_dirname 结尾
   - voice_upload_max_bytes == voice_upload_max_mb * 1024 * 1024
   - require_jwt_secret() 在未配置时抛 RuntimeError（用 monkeypatch 或 cache_clear 构造场景）
   - 密钥字段的 repr/str 中不出现明文（验证 SecretStr 生效）
   - **【D40】`asr_local_base_url` 的默认值是 `""`；`asr_local_base_url_normalized`
     对 `"  http://127.0.0.1:8770/  "` 返回 `"http://127.0.0.1:8770"`、对 `""`/`"   "` 返回 `""`**
   - **【D40】`asr_uses_local_channel` 仅在 `asr_provider == "local"` 时为 True；
     且 `asr_provider` 的 Literal 取值**没有**被改成 `"cloud"`（断言默认值仍是 `"bailian_streaming"`）**
   - **【D40】`asr_fallback_model_size` / `asr_fallback_device` 的类型与默认值未被改动
     （断言 `"base"` 与 `"cpu"`，防止被"顺手清理"）**
   注意 get_settings() 有 lru_cache，测试中需用 get_settings.cache_clear() 重置。
10. 跑 pytest，确认新增用例通过【且原有 39 个用例不回归】。
11. 撰写执行报告。

【验收标准】
- [ ] config.py 中既有字段的名称/类型/默认值【全部未变】，唯一例外是
      asr_fallback_enabled 由 True 改为 False（附 git diff 证明改动范围）；
      **`asr_provider` 的 Literal 取值仍为 `"bailian_streaming"`，未被改成 `"cloud"`**
- [ ] 新增了 5 组共 15 个配置字段（JWT 2 个、沙箱文件与限流 5 个、出站校验 5 个、
      语音上传 2 个、**ASR 本地通道 1 个（`asr_local_base_url`，D40）**），命名全部 snake_case
- [ ] **【D40】`asr_local_base_url` 默认值为 `""`（未写死任何端口）；
      `asr_fallback_model_size` / `asr_fallback_device` 的类型与默认值未被改动，
      只在注释中标明了 D40 语义变化**
- [ ] jwt_secret 为 SecretStr 类型，且新增了 require_jwt_secret() 方法
- [ ] 新增 8 个计算属性，均能正确处理多种分隔符与空值
      （含 **`asr_uses_local_channel`** 与 **`asr_local_base_url_normalized`**）
- [ ] sandbox_temp_path 基于 tempfile.gettempdir()，返回绝对路径
- [ ] asr_streaming_url 的默认值【未被修改】，报告中说明了原因与后续处理方式
- [ ] tts_provider 的类型【未被收窄】，只在注释中标明 edge 分支已废弃
- [ ] .env.example 已为全部新变量补占位与注释，且【无任何真实密钥值】；
      **`ASR_LOCAL_BASE_URL` 的注释明确写出「由 G0-7 实测端口后填写，留空表示本地通道未配置」**
- [ ] tests/test_config.py 新建，覆盖上述 12 类断言
- [ ] pytest 全部通过（原 39 个 + 新增），附输出末尾
- [ ] 未修改 config.py 与 .env.example、tests/test_config.py 之外的任何文件（附 git status）
- [ ] 报告含：给 T1 的提示（sandbox_config_snapshot 需补新字段）、
      给 T2 的提示（voice_upload_max_*、require_jwt_secret **、`asr_local_base_url` 与
      `asr_uses_local_channel` 已就位；本地通道地址需从 G0-7 回填后才能联调**）、
      给 T7 的提示（jwt_secret / jwt_algorithm_list 已就位）

【上报条件】
- 发现 llm.py / asr.py / sandbox_guard.py 等文件读取了本任务要改的字段，
  且改默认值会导致它们行为变化（asr_fallback_enabled 除外，那项已授权）
- 需要在 config.py 中新增本卡未列出的字段才能满足 T1-T3 的需求
- .env.example 的现有结构与预期不符（例如它已经包含了 jwt_secret，
  或**已经存在 asr_local_base_url / 已写死了某个端口**）
- **G0-7 已产出本地服务端口，但该端口与 6379/8001/3306/8000/8080/5173 冲突**
- G0-5 的报告显示 asr_streaming_url 必须立即修改（那需要重新授权）
- pytest 原有 39 个用例出现任何失败

【执行报告格式】
# T0 执行报告
## 一、结论
## 二、config.py 改动明细（新增字段清单 + 三处注释修正 + 一处默认值修正 + git diff）
## 三、新增计算属性与方法说明
## 四、.env.example 改动明细
## 五、新增单测清单与 pytest 结果
## 六、给下游任务的提示（T1 / T2 / T7 各自需要注意什么）
## 七、asr_streaming_url 的待处理说明（依赖 G0-5）
## 八、D40 相关改动说明（asr_local_base_url / 双通道属性 / 语义注释），
      以及【给 G0-7 的接口约定】：请把实测好的本地服务端口回填到 .env.example
## 九、遗留问题与需人确认事项
````

---

## T1 · 六个工具执行层 + L1 沙箱补齐

````markdown
【任务编号】T1
【智能体角色】AG-PY-TOOL（Python 工具与安全）
【驱动者】成员 A
【前置依赖】T0 已合并（需要它新增的 file_read_max_mb / file_type_blocklist /
            tool_rate_limit_per_min / sandbox_temp_path / web_scrape_* 等配置项）；
            G0-2 已冻结 skills 表为 8 条；G0-5 已确认 enable_search 可用

【任务目标】
把 P1 的 6 个工具从"只有元数据"变成"真能执行"，并补齐 L1 沙箱缺失的 4 个拦截维度。
现状：app/tools/registry.py 里的 ToolSpec 只是【元数据目录】（描述名、参数、阶段），
file_search / file_read / file_write 的【执行函数完全不存在】，需从零写；
app/safety/sandbox_guard.py 的 6 个 L1 维度只实现了 1 个（文件路径），
且三处白名单根缺了临时目录。

这是 P1 最大的一张卡，【必须按下方顺序分三步推进，不要一次全铺开】：
第一步 file 三件 → 第二步 L1 沙箱补齐 → 第三步 web 两件 + system_monitor。

【权威依据】
1. doc/电子规划/p1/P1落地设计.md —— §四（6 个工具的逐个规格：参数、返回结构、安全约束）、
   §4.7（出站校验的完整规则）、§4.8（工具清单冻结表）、§1.2（S1-S12 安全验收用例）、
   §9.1-§9.2（错误码映射，【错误码已冻结不得新增】）
2. doc/安全沙箱设计.md v2.0 —— §3.1（三处白名单根）、§3.2（路径校验的正确实现，不得退化）、
   §3.3（出站校验要拦哪些地址段）、§3.4（工具门禁）
3. doc/架构决策记录.md v1.7 —— D15（exec 类工具 P0/P1 禁用）、D16（产出落盘 output/）、
   D28（100MB 上限、不支持视频）、D32（L1 四维 P1 落地）、D36（P1 六个工具）、
   D37（web_search 用百炼 enable_search、web_scrape 用 httpx 直抓）、§11.2、§11.3
4. 现有代码（【先逐个读完再动手】）：
   - ai-python/app/safety/sandbox_guard.py（191 行，路径校验已实现且质量良好）
   - ai-python/app/tools/registry.py（181 行，ToolSpec / ToolRegistry / get_tool_registry）
   - ai-python/app/schemas/common.py（ErrorCode 冻结码表、ApiError、NotImplementedYetError、
     PHASE_GATE_MESSAGE）
   - ai-python/app/core/config.py（T0 已扩展，读它确认新字段名）

【已核实的现有接口，必须复用，不要另写一套】
app/safety/sandbox_guard.py 已提供：
- PHASE_BLOCKED_TOOLS = frozenset({"shell_exec", "code_exec"})
- ToolBlockedError(tool_name, reason)  → code 40301, http 403
- PathNotAllowedError(path)            → code 40301, http 403, message "无权限访问"
- is_tool_blocked(tool_name) -> bool
- guard_tool_call(tool_name) -> None           # 命中门禁即抛 ToolBlockedError
- guard_tools(tool_names) -> None              # 批量门禁
- default_allowed_roots(workspace_path=None) -> list[Path]
      现返回 [settings.sandbox_output_path] + 可选 workspace_path，【缺临时目录，要补】
- is_path_allowed(path, allowed_roots) -> bool
      内部用 Path.expanduser().resolve(strict=False) + os.path.normcase + os.path.commonpath
- resolve_safe_path(path, *, workspace_path=None, extra_roots=None, must_exist=False) -> Path
      校验失败抛 PathNotAllowedError；must_exist=True 且不存在时抛 ApiError(40401, http 404)
- sandbox_config_snapshot() -> dict

app/tools/registry.py 已提供：
- ToolSpec(code, name, description, category, phase, requires_sandbox=False, parameters={})
  以及 spec.enabled 属性（= not is_tool_blocked(spec.code)）
- _BUILTIN_TOOLS 现有 5 条：file_search / file_read / file_write（phase=P1）、
  code_exec / shell_exec（phase=P2, requires_sandbox=True）
  【缺 web_search / web_scrape / system_monitor，要补】
- ToolRegistry(tools=None)：register / get / list_all / list_enabled /
  assert_invokable(code) / to_catalog()
- get_tool_registry() 进程内单例

app/schemas/common.py 已提供：
- ErrorCode 的 13 个【冻结】码值（不得新增）：200/40001/40002/40003/40101/40301/
  40401/40402/40901/40902/40903/42901/50001
- PHASE_GATE_MESSAGE = "P2 阶段开放"
- ApiError(code, message, http_status=400)
- NotImplementedYetError(message) → code 50001, http 501
- InternalResponse / ok() / fail()

【可写路径】
- ai-python/app/tools/**（registry.py 与新建的 file_tools.py / web_tools.py / system_tools.py /
  base.py 等）
- ai-python/app/safety/**（sandbox_guard.py 与新建的 net_guard.py）
- ai-python/app/schemas/common.py（【仅限】新增 4 个异常类，不得改 ErrorCode 类本身）
- ai-python/tests/test_tools_file.py、test_tools_web.py、test_tools_system.py、
  test_sandbox_guard.py、test_net_guard.py（新建）
- doc/电子规划/p1/wave1-报告/T1-报告.md（新建）

【禁止改动】
- 【不得修改 ErrorCode 类的任何码值或新增码值】。它已冻结且与 Java 的 ResultCode.java 共用。
  新场景一律复用现有码 + 靠 http_status 与 message 区分（映射见 P1落地设计 §9.2）。
- 不得放宽 sandbox_guard.py 的任何现有校验逻辑，只能【新增】维度。
  特别是 is_path_allowed 的 resolve() + normcase() + commonpath() 三段式【不得退化】为
  startswith()——《P1_AI原型阶段规划.docx》§3.4 的示例代码就是 startswith 写法，
  那份文档已降级 L3 无效力，它的写法可被大小写变体与前缀相似目录绕过，【不要照抄】。
- 不得修改 resolve_safe_path / is_path_allowed / guard_tool_call 的函数签名
  （T6 编排层与既有测试都在调它们）。
- 不得实现 shell_exec / code_exec（D15：P0/P1 禁用，命中即返回「P2 阶段开放」）。
- 不得引入 Pyodide / langchain-sandbox（方案已废弃，ADR §11.1）；
  不得引入 Playwright（D37：渲染型抓取属 P2）。
- 不得修改 app/core/**（含 config.py、llm.py）、app/services/**、app/routers/**、
  app/schemas/ 下 common.py 之外的文件——那些属其他智能体。
  特别是【不要改 app/schemas/internal.py】，即使你觉得需要（属 AG-PY-CORE）。
- 不得修改 database/**、contracts/**、backend-java/**、frontend/**。
- file_write 【只允许写入 output/ 目录】，不得放开写 workspace 或任何白名单外位置。

【已知陷阱】
1. 错误码不能新增，但 P1落地设计 §9.2 要求 4 个新异常类
   （FileTypeBlockedError / OutboundBlockedError / RateLimitedError / UpstreamError）。
   它们都继承 ApiError，构造时传【现有冻结码】：
   - FileTypeBlockedError → ErrorCode.FORBIDDEN(40301), http 403
   - OutboundBlockedError → ErrorCode.FORBIDDEN(40301), http 403
   - RateLimitedError     → ErrorCode.TOO_MANY_REQUESTS(42901), http 429
   - UpstreamError        → ErrorCode.INTERNAL_ERROR(50001), http 502
   - 文件超 100MB / 音频超上限 → 直接用 ApiError(ErrorCode.PARAM_INVALID, msg, http_status=413)
   参照现有 ToolBlockedError / PathNotAllowedError 的写法，风格保持一致。
2. 安全消息【不得回显敏感细节】。PathNotAllowedError 现有的 message 是"无权限访问"，
   具体路径只写日志（logger.warning）不进响应体——这个做法要保持。
   同理 OutboundBlockedError 不要回显被拦的具体 IP，FileTypeBlockedError 可以回显扩展名。
   依据：安全沙箱设计 §8 审计日志 + ADR §13「不把堆栈/密钥回显给客户端」。
3. 出站校验【必须先解析 DNS 再校验 IP】，不能只比对域名字符串——
   否则攻击者注册一个解析到 127.0.0.1 的域名就能绕过。
   而且要校验解析出的【全部】A/AAAA 记录，任一命中即整体拒绝（防 DNS 多记录绕过）。
4. httpx 的 follow_redirects 默认是 False。如果开启，必须注册重定向钩子
   【每一跳都重新校验】——用外网 302 跳转到内网是最常见的 SSRF 绕过手法。
   若实现逐跳校验有困难，可以【先关闭重定向】（follow_redirects=False）并把
   3xx 作为错误返回，这比开了重定向却不校验要安全。在报告里说明选了哪种。
5. DNS 校验与实际连接之间存在 TOCTOU 窗口。P1 可接受该残余风险，
   但必须在代码里写 # TODO(P2) 标注，说明 P2 在联网沙箱内用容器网络策略彻底解决。
6. 限流是【每 Agent 每分钟 60 次】，不是全局。需要一个按 agent_id 分桶的计数器。
   P1 用进程内内存实现即可（Redis 版本属 P2），但要注意：
   进程内实现在多 worker 下不准，代码里要注明这个限制。
   计数器的 key 建议用 agent_id，窗口用滑动窗口或固定分钟窗口都可以，
   固定窗口实现简单，注明其边界突发问题即可。
7. 文件类型黑名单要检查【扩展名】，且必须大小写不敏感（Windows 下 .EXE 与 .exe 等价）。
   T0 已提供 settings.file_type_blocklist_set（已统一小写并带前导点），直接用。
8. 100MB 上限的检查要在【读取之前】用 os.path.getsize() 做，不要读进来再判断——
   读一个 2GB 文件会直接把进程内存打爆。
9. 文本截断（20000 字符）时必须置 truncated=True 并在 message 里说明截断位置，
   【禁止静默截断】。这是 P1落地设计 §4.2 的明确要求。
10. file_read 支持 .docx 用 python-docx，其导入名是 docx 不是 python_docx。
    .xlsx 用 openpyxl。.pdf 用 pypdf（【不是】已废弃的 PyPDF2——
    《P1_AI原型阶段规划.docx》§2.2 写的是 PyPDF2，那份文档已作废，
    environment.yml 里装的也是 pypdf）。
11. .doc / .xls 旧格式【不支持】（需 LibreOffice 转换，P1 不做），
    要返回明确的"不支持的格式"提示，不要静默失败或抛未捕获异常。
    视频格式一律拒绝（D28 明确"不支持视频，视频不进沙箱"）。
12. file_search 遍历时，对每个命中项要【再校验一次】路径——
    白名单目录内部也可能有指向外部的 junction/符号链接。
    resolve_safe_path 用了 resolve()，能处理这个，但前提是你对每个结果都调它。
13. file_search 结果上限 50 条，超出置 truncated=True（P1落地设计 §4.1）。
14. web_search 走百炼 enable_search，但【不要在本任务里直接调 openai SDK】——
    app/core/llm.py 是受保护文件且已封装好 build_chat_model()。
    正确做法：通过 llm.build_chat_model("chat") 拿到模型，
    用 model_kwargs / extra_body 传 enable_search。
    【注意】llm.py 的 _build_extra_body() 目前只放 enable_thinking，
    传 enable_search 需要走 build_chat_model 的 **overrides 参数或 model.bind()。
    如果发现无法在不改 llm.py 的前提下传入 enable_search，【立即上报】——
    llm.py 属受保护文件，改它需要单独授权。
    另外要按 D37 抽象出 SearchProvider 协议，BailianSearchProvider 为 P1 唯一实现。
15. web_search 返回的是模型汇总文本，可能【没有】原始结果列表。
    P1落地设计 §4.5 明确：results 可能为空，【不得伪造链接列表】。
16. system_monitor 的 process 明细【不得包含其他用户的进程命令行】
    （命令行里可能有密钥），只返回进程名与 PID（P1落地设计 §4.4）。
17. registry.py 要新增 handler 绑定。ToolSpec 是 frozen dataclass，
    加字段时注意 handler 需要 Optional 且默认 None，否则会破坏现有的构造调用。
    Callable 类型若用 Awaitable 要注意 frozen dataclass 的默认值处理。
18. 补登记 web_search / web_scrape / system_monitor 时，phase 一律填 "P1"，
    且要与 G0-2 冻结后的 seed.sql 的 8 条【逐项一致】
    （skill_code / phase 都要对上；seed 里 code_exec 与 shell_exec 的 is_active=0）。
19. 三处白名单根补临时目录时，用 T0 新增的 settings.sandbox_temp_path。
    【要不要自动创建该目录】需要判断：如果目录不存在就拒绝访问，
    那第一次用一定会失败。建议在 default_allowed_roots 里只返回路径，
    由 file_write 在实际写入前 mkdir(parents=True, exist_ok=True)——
    但【只能创建 sandbox_temp_path 自身及其子目录】，绝不能 mkdir 任意路径。
    在报告里说明你的选择与理由。

【动作】
=== 第一步：file 三件（先做完并测通，再进第二步）===
1. 读现有 sandbox_guard.py 与 registry.py 全文，确认可复用的接口。
2. 新建 app/tools/base.py，定义统一的工具返回结构（P1落地设计 §四）：
   class ToolResult(BaseModel):
       tool: str; ok: bool; data: Any = None; message: str = ""
       truncated: bool = False; elapsed_ms: int = 0
   并定义工具执行函数的统一签名协议（ToolHandler）。
3. 新建 app/tools/file_tools.py，实现 file_search / file_read / file_write：
   - 每个函数入口先 registry.assert_invokable(code)（或由调用方保证），
     再 resolve_safe_path(...)，然后才做实际 IO
   - file_search(path, pattern, recursive=True)：上限 50 条，每个命中项再校验一次路径
   - file_read(path, page=None)：类型黑名单 → 大小检查（getsize，超 100MB 抛 http 413）
     → 按扩展名分派 pypdf / docx / openpyxl / 纯文本 → 超 20000 字符截断并置 truncated
   - file_write(path, content, mode="w")：【根限定为 settings.sandbox_output_path】，
     类型黑名单同样适用（禁写可执行体），写完返回路径与字节数。
     【注意】落库到 outputs 表由 services/java_callback.py 负责，那属 AG-PY-STATE，
     本任务【不要】调 java_callback，只在 ToolResult.data 里返回足够信息，
     并在报告中说明 T7 需要接手落库。
4. 在 registry.py 的 ToolSpec 增 handler 字段，把三个 file 工具绑定到执行函数。
5. 写 tests/test_tools_file.py，覆盖 P1落地设计 §1.2 的 S1-S6 用例 +
   四种格式的真实读取 + 截断行为 + file_write 的根限定。
6. 跑 pytest 确认通过。

=== 第二步：L1 沙箱补齐（D32 的四个维度）===
7. 在 sandbox_guard.py 的 default_allowed_roots() 补第三处根 settings.sandbox_temp_path
   （安全沙箱设计 §3.1 根 #2，当前缺失）。【只加这一行逻辑，不要重构其他部分】。
8. 在 sandbox_guard.py 新增文件类型校验函数（如 assert_file_type_allowed(path, mode)），
   用 settings.file_type_blocklist_set，大小写不敏感，违规抛 FileTypeBlockedError。
9. 在 sandbox_guard.py 新增文件大小校验函数（如 assert_file_size_allowed(path)），
   用 os.path.getsize() 与 settings.file_read_max_mb，超限抛 ApiError(PARAM_INVALID, http 413)。
10. 新建 app/safety/rate_limit.py（或放进 sandbox_guard.py，自行判断并说明），
    实现按 agent_id 分桶的每分钟限流，阈值取 settings.tool_rate_limit_per_min，
    超限抛 RateLimitedError。注明"进程内实现，多 worker 下不准，Redis 版属 P2"。
11. 新建 app/safety/net_guard.py，实现 assert_outbound_allowed(url) -> 解析出的 IP 列表：
    按 P1落地设计 §4.7 与安全沙箱设计 §3.3 的完整规则：
    协议限 http/https → 端口限 settings.web_scrape_allowed_port_set →
    域名命中 settings.web_scrape_allowed_domain_list（空白名单则拒绝全部）→
    DNS 解析全部 A/AAAA 记录逐个校验，拒绝 127.0.0.0/8、::1、10/8、172.16/12、
    192.168/16、169.254/16（含 169.254.169.254）、224/4、0/8、240/4、fc00::/7、fe80::/10
    → 返回解析出的 IP 供调用方直连。违规抛 OutboundBlockedError。
    用 ipaddress 标准库判断网段，不要手写字符串比较。
12. 在 app/schemas/common.py 新增 4 个异常类（FileTypeBlockedError / OutboundBlockedError /
    RateLimitedError / UpstreamError），【不改 ErrorCode】，码值按【已知陷阱】第 1 条。
13. 更新 sandbox_config_snapshot()，把新增的门禁信息纳入（类型黑名单、大小上限、
    限流阈值、临时目录根、出站白名单条数）——【只加字段，不删既有字段】，
    因为 tests/test_health.py 可能在断言它。
14. 写 tests/test_sandbox_guard.py（补充用例）与 tests/test_net_guard.py，
    覆盖 S1-S6 与 S7-S9。net_guard 的测试要用 monkeypatch 伪造 DNS 解析结果，
    【不要在单测里发真实网络请求】。
15. 跑 pytest。

=== 第三步：web 两件 + system_monitor（D36/D37）===
16. 新建 app/tools/web_tools.py：
    - 定义 SearchProvider 协议与 BailianSearchProvider 实现（用百炼 enable_search）
    - web_search(query, max_results=5)：返回 {answer, results?}，results 可能为空，
      【不得伪造链接】。上游失败抛 UpstreamError(502)。
    - web_scrape(url, extract_text=True)：先 assert_outbound_allowed(url) →
      用 httpx.AsyncClient 直抓（超时取 settings.web_scrape_timeout_*，
      follow_redirects 按【已知陷阱】第 4 条决定）→ 响应体上限
      settings.web_scrape_max_response_mb，超限置 truncated →
      用 selectolax 解析出 title 与正文文本 → 返回
      {url, status_code, title, text, content_type, byte_size}。
      非 http(s) 协议（file:// / ftp:// / gopher://）直接拒绝。
      遇到需要 JS 渲染的页面，返回明确的"需渲染，P2 支持"提示，【不要】返回空白正文。
17. 新建 app/tools/system_tools.py：system_monitor(metric="all")，用 psutil，
    返回 {cpu_percent, memory_total, memory_used, memory_percent, disk_total, disk_used,
    process_count}；metric="process" 时只返回进程名与 PID，【不含命令行】。
18. 在 registry.py 补登记 web_search / web_scrape / system_monitor 三条 ToolSpec
    （phase="P1"、category 分别为 web/web/system），并绑定 handler。
    核对补登记后的清单与 G0-2 冻结的 seed.sql 8 条【逐项一致】。
19. 写 tests/test_tools_web.py 与 tests/test_tools_system.py。
    web_search 的测试要 mock 掉 LLM 调用（不要真发请求、不要消耗额度）；
    web_scrape 的测试要 mock httpx，重点测【出站校验被触发】的路径。
20. 跑完整 pytest，确认原有用例（39 个 + T0 新增）全部不回归。
21. 撰写执行报告。

【验收标准】
- [ ] 6 个工具（file_search / file_read / file_write / system_monitor / web_search /
      web_scrape）全部有可执行的 handler，且 registry.assert_invokable() 之后能取到
- [ ] registry.py 的工具清单与 seed.sql 的 8 条【逐项一致】（附两边的实际输出对比）
- [ ] code_exec / shell_exec 仍被门禁拦截，返回 40301 + 「P2 阶段开放」
- [ ] default_allowed_roots() 返回【三处】根（output / workspace_path / 临时目录）
- [ ] P1落地设计 §1.2 的 S1-S10 十条安全用例【全部有对应单测且通过】：
      S1 白名单外路径、S2 `..` 穿越、S3 Windows 大小写变体、S4 junction/符号链接、
      S5 可执行体扩展名、S6 >100MB→413、S7 内网/环回/元数据/非法端口、
      S8 302 跳转到内网、S9 每分钟第 61 次→429、S10 exec 类工具→40301
- [ ] ErrorCode 类【未被修改】（附 git diff 证明），4 个新异常类复用冻结码值
- [ ] is_path_allowed 仍是 resolve()+normcase()+commonpath() 三段式，【未退化为 startswith】
- [ ] resolve_safe_path / is_path_allowed / guard_tool_call 的函数签名未变
- [ ] net_guard 的单测【不发真实网络请求】（用 monkeypatch 伪造 DNS）
- [ ] file_read 覆盖 PDF/DOCX/XLSX/TXT 四种真实读取，且用的是 pypdf 而非 PyPDF2
- [ ] 文本截断置 truncated=True 且 message 说明位置；file_search 超 50 条同样处理
- [ ] file_write 的根严格限定在 output/，尝试写 workspace 或白名单外被拒
- [ ] web_search 通过 SearchProvider 抽象调用，BailianSearchProvider 是唯一实现，
      且【未修改 app/core/llm.py】
- [ ] web_scrape 的出站校验在重定向场景下每跳都生效（或已关闭重定向并说明）
- [ ] system_monitor 的 process 明细不含命令行字段
- [ ] sandbox_config_snapshot() 只增不删，tests/test_health.py 不回归
- [ ] pytest 全部通过（原有 + T0 新增 + 本任务新增），附输出末尾
- [ ] 未修改 app/core/**、app/services/**、app/routers/**、database/**、contracts/**
      （附 git status）

【上报条件】
- 无法在不修改 app/core/llm.py（受保护文件）的前提下给百炼传 enable_search 参数
- seed.sql 冻结后的 skills 清单与 P1落地设计 §4.8 的表格不一致（说明 G0-2 没做对）
- 需要新增 ErrorCode 码值才能表达某个拦截场景（那属修改冻结码表，需走 ADR 决策）
- tests/test_health.py 对 sandbox_config_snapshot() 有强断言，导致无法新增字段
- resolve_safe_path 的现有行为与本任务的需求冲突（例如它不允许 must_exist=False 的写入场景）
- 需要引入 P1落地设计 §十 之外的新依赖
- 发现 sandbox_guard.py 现有实现存在【真实的安全漏洞】（不是本任务要补的维度缺失，
  而是既有逻辑有问题）——这类必须立即上报，不要自行大改受保护的既有逻辑

【执行报告格式】
# T1 执行报告
## 一、结论
## 二、三步推进的实际顺序与各自产出
## 三、6 个工具的规格实现对照（参数 / 返回 / 安全约束，逐工具）
## 四、L1 四个新维度的实现说明（含限流的窗口策略与多 worker 限制）
## 五、net_guard 的拦截规则清单与 DNS 校验实现方式
## 六、重定向策略的选择（逐跳校验 or 关闭重定向）与理由
## 七、S1-S10 安全用例的覆盖对照表
## 八、registry.py 与 seed.sql 的一致性核对结果
## 九、给 T6（编排层）的接口说明：如何取 handler、如何传 workspace_path、
      如何处理 ToolResult 与 truncated
## 十、给 T7 的移交项：file_write 的产出落库
## 十一、pytest 完整结果
## 十二、遗留问题、TODO(P2) 标注清单、需人确认事项
````

---

## T2 · ASR 与 TTS 真实实现

````markdown
【任务编号】T2
【智能体角色】AG-PY-VOICE（Python 语音）
【驱动者】成员 A
【前置依赖】T0 已合并（voice_upload_max_*、require_jwt_secret、
            **asr_local_base_url 与 asr_uses_local_channel 已就位**）；
            G0-3 已产出 contracts/openapi/python-voice.yaml；
            G0-5 已给出【实测可用的】云端模型名、音色与接入地址；
            **G0-7 已把本地语音通道（SenseVoice-Small 独立服务）跑起来，
            并给出实测端口与 `asr_local_base_url` 的回填值**

【任务目标】
把 asr.py 与 tts.py 从骨架变成真实现，并把 voice.py 的鉴权从内部密钥改为 JWT。
现状：asr.py(155 行) 与 tts.py(112 行) 的实质函数全部抛 NotImplementedYetError；
voice.py 挂的是 X-Internal-Key，而它要被浏览器里的 Vue 页面调用（D14），
前端持不了内部密钥，写进前端等于泄漏——这违反 ADR §8 的既有铁律。
【D40 变更】本任务的 ASR 要按**双通道**实现，**不是**"云端 + 一个库形式的兜底"：
- 云端通道 = 百炼实时型号（DashScope WebSocket，D18）
- 本地通道 = **SenseVoice-Small 独立 HTTP 服务**（OpenAI 兼容，D40），
  **不是** faster-whisper，也**不是**把 funasr/torch 装进主环境
- `config.asr_provider` 选主通道（取值只有 `"bailian_streaming"` 与 `"local"`），
  另一条为切换目标；`ASR_FALLBACK_ENABLED=true` 时才做自动切换

【⚠️ 开工前必读：G0-5 的实测结论优先于一切文档】
ADR D18/D19 记录的模型名与接入地址，与百炼官方文档当前示例【不一致】：
- ASR：ADR 记 qwen-audio-3.1-asr-flash-streaming，官方示例是 qwen3-asr-flash-realtime
- ASR 地址：ADR 记 wss://dashscope.aliyuncs.com/api-ws/v1/inference，
  官方是 wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime
- TTS：ADR 记 qwen-audio-3.1-tts-flash + longanwen_v3.1，
  官方国际站示例是 qwen-audio-3.0-tts-flash + longanhuan_v3.6
【以 G0-5 报告里实测可用的那一组为准】。若 G0-5 尚未完成或结论不明，
【立即停止并上报】，不要凭文档猜一个型号写进代码——猜错了后面全要返工。
若实测结果与 config.py 的默认值不同，需要改 config.py 的默认值，
那属于修改受保护文件，【上报由 AG-ARCH 授权】，不要自己改。

【⚠️ 同样必读：G0-7 的本地通道实测结论】
本地通道**不是**在 asr.py 里加载模型，而是调用一个**已由 G0-7 部署好的独立 HTTP 服务**：
- 服务地址从 `settings.asr_local_base_url` 读（T0 已加此字段，默认空串）
- **若 `asr_local_base_url` 为空**，说明 G0-7 尚未回填端口 →
  `"local"` 通道应返回**明确的不可用错误**（`UpstreamError(50001, http 502)`，
  message 说明"本地语音通道未配置"），**不得**静默返回空文本、**不得**改走云端冒充成功
- G0-7 的验收里已包含"**断网后仍能用本地文件启动**"，本任务应据此
  设计断网场景下的可用性判断（断网 ≠ 本地通道不可用）

【权威依据】
1. G0-5 执行报告（doc/电子规划/p1/gate0-报告/G0-5-报告.md）——【最高优先】，
   实测可用的模型名、音色、接入地址、SDK 版本、手动模式是否可用
   **+ G0-7 执行报告（doc/电子规划/p1/gate0-报告/G0-7-报告.md）——【本地通道最高优先】**，
   实测端口与 `asr_local_base_url` 回填值、接口形态、断网可用性、CPU 占用
2. doc/电子规划/p1/P1落地设计.md —— §3.1（传输形态与鉴权）、§3.2（音频参数）、
   §3.3（ASR 双通道实现要点）、§3.4（TTS 实现要点）、**§10.0（双通道配置语义）**、
   **§10.2（兜底开关的新语义）**、**§10.5（本地通道对接约定）**、§9.2（错误码映射）
3. doc/架构决策记录.md v1.7 —— D18（云端 ASR 通道）、D19（云端 TTS，model 与 voice 必须同系列）、
   **D40（双通道 + 本地通道为 SenseVoice-Small 独立服务；D20 的 faster-whisper 部分已作废）**、
   D26（音频格式）、D31（P1 整段上传，流式推 P2）、
   D37、§8（用户侧全部走 JWT）、§13 已知风险第 1/2 条
4. contracts/openapi/python-voice.yaml（G0-3 产出，接口契约唯一真源）
5. 现有代码：ai-python/app/services/asr.py、tts.py、app/routers/voice.py、
   app/schemas/voice.py、app/core/config.py（只读）
6. 百炼官方文档（实现时实际查阅，不要凭记忆）：
   https://help.aliyun.com/zh/model-studio/qwen-asr-realtime-python-sdk
   https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-python-sdk

【已核实的现有接口，必须在【不改动公开签名】的前提下填充实现】
asr.py 已有：
- AsrResult(text, provider, is_fallback=False, session_id=None, raw_events=[])
- asr_config_snapshot() -> dict（不含密钥，用于日志与自检）
- StreamingAsrSession(language=None, session_id=None)：
  open() / push_audio_chunk(chunk: bytes) -> Optional[str] / finish() -> AsrResult / close()
  【这是 P2 的流式形态，D31 定 P1 不做。本任务可保持其骨架状态，
   但要把 TODO 注释从 TODO(P1) 改为 TODO(P2) 并说明依据 D31】
- _transcribe_via_dashscope(payload: VoiceAsrRequest) -> AsrResult   ← 【要实现】（云端通道）
- _transcribe_local_fallback(payload: VoiceAsrRequest) -> AsrResult  ← 【要实现】（本地通道）
  【D40 重要】这个函数名里的 "fallback" 是历史命名，**现在它就是本地通道的实现**：
  它既会在 `asr_provider == "local"`（本地为主通道）时被调用，
  也会在自动切换时被调用。**不要**在这里加载 faster-whisper / funasr / torch——
  它是**一个 httpx 调用**，目标地址是 G0-7 部署的独立服务。
  函数名可以保留（避免无谓改动），但**必须重写 docstring**，去掉 faster-whisper 的描述。
- transcribe(payload: VoiceAsrRequest) -> VoiceAsrResponse
  【已实现分派逻辑】：按 settings.asr_provider 选通道，再组装 VoiceAsrResponse。
  这个函数【不要改】，只填它调用的两个内部函数。
  【D40 提醒】现有分派是 `if settings.asr_provider == "local": 本地 else: 云端`。
  **保持它**——这与双通道语义完全一致。若你要新增「主通道失败自动切另一条」，
  **必须挂在 `settings.asr_fallback_enabled` 为真的前提下**（见【已知陷阱】第 10 条）。
schemas/voice.py 已有（受保护，不要改）：
- VoiceAsrRequest(audio_base64, audio_format="pcm", sample_rate=16000, language=None, session_id=None)
- VoiceAsrResponse(text, session_id=None, provider="bailian_streaming", is_fallback=False)
- VoiceTtsRequest(text, session_id=None, instruction=None)
- VoiceTtsResponse(audio_base64, audio_format="mp3", sample_rate=24000, session_id=None)
config.py 已有（T0 之后）：
- asr_provider(`"bailian_streaming"|"local"`，默认 `"bailian_streaming"`) / asr_streaming_url /
  asr_model / asr_language / asr_enable_itn /
  asr_hot_word_list / asr_context_prompt / asr_fallback_enabled(默认已改 False) /
  asr_fallback_model_size(**D40 后仅兼容保留，勿读**) / asr_fallback_device(**作用于本地独立服务**)
- **asr_local_base_url（T0 新增，D40；默认 `""`）
  + asr_local_base_url_normalized（属性，已去掉末尾 `/`；空串=未配置）
  + asr_uses_local_channel（属性，= `asr_provider == "local"`）**
- tts_provider / bailian_tts_model / bailian_tts_voice / bailian_tts_format /
  bailian_tts_sample_rate / bailian_tts_instruction
- voice_upload_max_mb / voice_upload_max_bytes / voice_upload_max_seconds（T0 新增）
- require_dashscope_key() / require_jwt_secret()

【可写路径】
- ai-python/app/services/asr.py
- ai-python/app/services/tts.py
- ai-python/app/routers/voice.py
- ai-python/tests/test_voice_asr.py、test_voice_tts.py（新建）
- doc/电子规划/p1/wave1-报告/T2-报告.md（新建）

【禁止改动】
- 不得修改 app/schemas/voice.py（受保护，且已按 D31 的整段上传形态设计好了）
- 不得修改 app/core/config.py 与 app/core/llm.py（受保护）。
  若实测模型名与 config.py 默认值不同，【上报】而不是自己改。
- 不得修改 transcribe() 的公开签名与分派逻辑（routers/voice.py 在调它）
- 不得修改 app/routers/ws.py、app/services/java_callback.py（属 AG-PY-STATE，Wave 2 的 T7）
- 不得修改 contracts/**（属 AG-ARCH）
- 【绝对禁止】用静音音频、占位音频、空字符串或任何伪造数据冒充识别/合成结果。
  tts.py 第 103 行的注释已明令禁止这一点；asr.py 第 25 行也写了"不返回伪造文本"。
  失败就抛 UpstreamError(502) 或 NotImplementedYetError(501)，让调用方知道真相。
- 【绝对禁止】把 DASHSCOPE_API_KEY 或任何密钥写入代码、注释、日志、测试固件。
  取密钥一律用 settings.require_dashscope_key()，且只在真正发起调用处取用。
- 不得改用 OpenAI 兼容客户端调**百炼** ASR/TTS——百炼语音模型不在 OpenAI 兼容协议内，
  误用会直接失败（ADR §13 第 2 条）。**云端通道**必须走 dashscope 原生 SDK。
  【D40 例外】**本地通道恰恰是 OpenAI 兼容接口**（`/v1/audio/transcriptions`），
  但它**不是**百炼、也**不经过 dashscope SDK**——用 httpx 直接打 multipart
  请求即可，**不要**为它引入 `openai` 包，也**不要**把两条通道共用一个客户端配置。
- 【D40】**不得在 asr.py 里导入或加载 faster-whisper / funasr / torch / torchaudio /
  modelscope**，也不得把它们加进 `environment.yml`（那是 G0-6 的范围，且已被 D40 明令禁止）。
  本地通道是**独立服务 + httpx 调用**，本仓库只做客户端。
- 不得引入 environment.yml 之外的新依赖（若 G0-6 已装好 dashscope/websockets/httpx 则够用）。
- 不得实现流式音频 WebSocket 端点（D31：属 P2）。
- 不得修改 app/core/config.py 中 `asr_provider` 的取值集合
  （只有 `"bailian_streaming"` 与 `"local"`；D40 文中的 "cloud" 只是叙述用语）。

【已知陷阱】
1. 【最重要的坑】TTS 的 model 与 voice 必须【同系列】，跨系列直接返回
   InvalidParameter（D19，ADR §13 反复强调）。G0-5 应该已经复现过这个报错，
   看它的报告拿到确切的错误消息形态，然后在代码里对这个错误做【明确的】异常转换——
   把 InvalidParameter 转成可读的 UpstreamError，message 提示"模型与音色不匹配"，
   而不是把百炼的原始报错直接抛给前端。
2. dashscope SDK 版本必须 >= 1.25.6（官方文档要求，G0-5 已确认实际版本）。
   ASR 的新 API 在 dashscope.audio.qwen_omni 模块下：
   from dashscope.audio.qwen_omni import OmniRealtimeConversation, OmniRealtimeCallback, MultiModality
   from dashscope.audio.qwen_omni.omni_realtime import TranscriptionParams
   【以 G0-5 实测确认的导入路径为准】，不要凭记忆写。
3. P1 是【整段上传】（D31），对应官方 SDK 的【手动模式】：
   update_session(..., enable_turn_detection=False)，送完音频后必须【手动调 commit()】，
   否则服务端不会提交识别。这是最容易漏的一步——开了 VAD 才会自动提交。
   G0-5 的验收标准里专门有一条"手动模式（commit）验证通过"，去看它的结论。
4. 官方示例的构造顺序有个反直觉的地方：先用 callback=None 构造 conversation，
   再把 conversation 注入 callback（callback.conversation = conversation）。
   因为 callback 里要调 conversation 的方法，存在循环引用。照官方写法来。
5. 音频帧大小：官方建议约 100ms/帧、每帧 1KB-16KB。
   官方示例的 chunk_size=3200 字节（=100ms @16kHz/16bit/mono）。
   【注意】ADR D26 的"200ms/块=6400 字节"是针对 MQTT/ESP32（P5）的规定，
   不是 ASR 上行帧的要求，不要混用。
6. 识别结果的事件字段名：中间结果在
   'conversation.item.input_audio_transcription.text' 事件里，取 response['text'] 与
   response['stash']；最终结果在 'conversation.item.input_audio_transcription.completed'
   事件里，取 response['transcript']。整段上传场景下【只取最终结果即可】，
   中间结果可以不拼接（P1 不需要边说边出字）。
7. 会话结束要调 end_session()（等 session.finished）再 close()，
   否则可能拿不到最终结果。注意超时保护：不能无限等，
   建议给 end_session 设一个上限（如 30 秒），超时按失败处理并 close()。
8. 热词与上下文：settings.asr_hot_word_list 与 asr_context_prompt 要注入识别参数。
   但【先查官方文档确认这两个参数在当前 SDK 版本里的实际传法】——
   TranscriptionParams 的官方签名里只有 language / sample_rate / input_audio_format，
   热词可能在别处或不被这个模型支持。若不支持，【不要硬塞】，
   在代码里注明"当前模型不支持热词，配置项保留待后续模型支持"，并在报告里说明。
   同理 asr_enable_itn（逆文本标准化）也要先确认是否有对应参数。
9. 【D40 重写】本地通道 = **调 G0-7 部署的独立 HTTP 服务**，不再是 faster-whisper。
   实现要点：
   - 地址：`settings.asr_local_base_url_normalized`；**为空即"未配置"**，
     直接给明确的不可用错误，不要拼出一个畸形 URL（如 `/v1/audio/transcriptions` 相对路径）去请求
   - 请求：`POST {base}/v1/audio/transcriptions`，multipart 传 `file`（音频字节）
     + `model`（G0-7 实测的服务端要求的模型名，如 `sensevoice-small`）+ `language=zh`
   - 用 **httpx.AsyncClient**（或同步 client 包 `run_in_threadpool`）。
     【关键】该服务本身是**同步阻塞**的单进程推理服务——这正是 D40 不让它进主环境的理由。
     你的调用**绝不能**阻塞 FastAPI 事件循环；同时要给**足够大的 read timeout**
     （CPU 推理首包可能数秒，超时太短会误判为不可用），并把超时值写在代码常量里、报告里说明。
   - 响应：OpenAI 风格 `{"text": "..."}`，**取 `text` 字段**（**不是**百炼的 `output.sentence.text`）。
     ⚠ SenseVoice 原始输出带 `<|zh|><|NEUTRAL|><|Speech|><|woitn|>` 这类语种/情感/事件标签，
     **必须**确认服务端已用官方 `rich_transcription_postprocess()` 清理过；若响应里仍带标签，
     **在 `asr.py` 侧再清一道**，绝不能让标签进入 `AsrResult.text`
     （会污染前端展示，也会让本卡的断言失败）。
   - **不需要**任何模型缓存/常驻逻辑（那是服务端的事，不是客户端的事）——
     `asr.py` 第 120 行原来那条"模型需常驻缓存"的 TODO 是针对 faster-whisper 的，
     **重写该函数时必须删掉它**。
   - 音频格式：百炼链路用 PCM（D26）。本地服务若要求 WAV 容器或文件扩展名，
     由你在调用前**封装/转换**（不要改 `schemas/voice.py`，也不要让前端感知差异）。
     转换方式（如给 PCM 加 44 字节 WAV 头，标准库 `wave` 即可）要在报告里写清楚。
10. 【D40 重写】触发条件要分清**两件不同的事**：
    - **主通道选择**：`settings.asr_provider`（`"local"` / `"bailian_streaming"`）。
      `transcribe()` 已实现，**不要改**。
    - **自动切换**：主通道失败时改用另一条。**只在 `settings.asr_fallback_enabled` 为真时**才做
      （T0 已把默认值改为 `False`，且 D40 明确了新语义：主→另一条，两个方向都算）。
      只在**可判定的失败**（连接失败 / 超时 / 上游 5xx）上切换；**参数错误、鉴权缺失不切换**
      （切了也是同样失败，只会把错误信息弄丢）。
      切换后必须：`AsrResult.is_fallback=True`、`provider` 写**实际使用**的通道、
      日志记录切换原因与两次耗时，**不记录音频内容**。
      【建议】P1 实现显式指定 + 可选自动切换，但**两条通道的失败信息都要保留**，
      不要用一个笼统的"识别失败"覆盖掉真正的根因（否则排障时会很难受）。
    - 【D40 边界】`asr_fallback_model_size` / `asr_fallback_device` **不要再读**（前者仅兼容保留、
      后者作用于服务端部署），读了会让 review 认为你没对齐 D40。
11. voice.py 改鉴权时：现在是
    router = APIRouter(prefix="/api/v1/voice", tags=["voice"],
                       dependencies=[Depends(require_internal_key)])
    要改成 JWT 校验。【复用 routers/ws.py 里已有的 JWT 校验逻辑】，
    不要另写一套。但注意 ws.py 的签名校验目前是 TODO(P1) 未实现（T7 负责补），
    所以这里要做好分工：
    - 本任务：把依赖从 require_internal_key 换成一个 JWT 依赖（如 require_jwt_user），
      该依赖的实现如果 ws.py 里已有可复用的就复用，没有就先建一个【会校验签名】的版本
      放在合适的公共位置
    - 【关键】如果 ws.py 的校验函数目前只验三段结构与 exp、不验签名，
      【不要复用它】——那会把安全缺口扩散到 voice 接口。
      正确做法：新建一个用 settings.require_jwt_secret() 做真实签名校验的依赖，
      并在报告里明确告知 T7 需要把 ws.py 也切到这个新依赖上。
    - 若你判断"新建 JWT 依赖"超出了 AG-PY-VOICE 的所有权范围
      （因为公共位置可能在 app/routers/ 或 app/core/ 下），【上报】由 AG-ARCH 决定放哪。
12. 上传上限校验（T0 提供的 voice_upload_max_bytes / voice_upload_max_seconds）
    要在【解码 base64 之后、调用百炼之前】做，超限抛 ApiError(PARAM_INVALID, http 413)。
    注意 base64 解码本身对超大输入也会耗内存，可以先用字符串长度做粗筛
    （base64 长度 × 3/4 ≈ 原始字节数）再解码。
13. 错误码：上游百炼调用失败用 UpstreamError(50001, http 502)（T1 已在 common.py 新增）；
    能力未实现用 NotImplementedYetError(501)。【不得新增 ErrorCode 码值】。
14. 日志：可以记录音频时长、格式、采样率、识别耗时、模型名，
    【绝不记录】音频内容、识别出的文本全文（可能含隐私）、密钥。
    识别文本最多记录前 N 个字符用于排障，且要在报告里说明这个取舍。

【动作】
1. 读 G0-5 报告，把实测可用的模型名、音色、接入地址、SDK 版本、
   手动模式结论、以及各类错误的实际形态抄录到自己的工作笔记里。
   【若报告缺失或结论不明，立即停止并上报】。
   **再读 G0-7 报告**：本地通道的服务地址、端口、接口路径、要求的 `model` 字段值、
   音频格式要求（是否需要 WAV 容器）、健康检查方式、断网启动方式、实测耗时与超时建议。
   【若 G0-7 报告缺失或端口未回填到 .env（`asr_local_base_url` 仍为空），
   立即停止并上报】——本地通道**必须**有可用的服务地址才能实现，
   不要自己猜一个端口或自己顺手把服务起起来（那超出本任务所有权）。
2. 读 asr.py、tts.py、voice.py、schemas/voice.py、config.py 全文，
   以及 contracts/openapi/python-voice.yaml。
3. 查阅官方 ASR / TTS Python SDK 文档，核对 G0-5 用到的 API 形态。
4. 实现 _transcribe_via_dashscope(payload)：
   base64 解码 → 上限校验 → 建会话（用实测的 model 与 url）→
   update_session（手动模式 enable_turn_detection=False + TranscriptionParams）→
   分帧 append_audio（约 3200 字节/帧）→ commit() → end_session() 等最终结果 →
   close() → 组装 AsrResult(provider="bailian_streaming", is_fallback=False)。
   全过程要有超时保护与异常转换（百炼错误 → UpstreamError，
   InvalidParameter 特别处理为可读提示）。
5. 【D40 重写】实现 _transcribe_local_fallback(payload)：**调用 G0-7 的独立 HTTP 服务**。
   流程：base64 解码 → 上限校验 → 若 `asr_local_base_url_normalized` 为空则抛
   明确的 `UpstreamError(50001, http 502)`（message："本地语音通道未配置"）→
   按 G0-7 要求把音频封装成所需格式（如 PCM 加 WAV 头）→
   `httpx` 发 `POST {base}/v1/audio/transcriptions`（multipart：`file` + `model` + `language`）→
   解析响应里的 `text` → 组装 `AsrResult(provider="sensevoice_local", is_fallback=<按是否切换触发>)`。
   - 【不要】加载 faster-whisper / funasr / torch，【不要】写模型缓存逻辑
   - 必须设**较长的 read timeout**（CPU 推理首包可能数秒），并把常量与理由写进报告
   - 非 200 或响应体缺 `text` → 抛 `UpstreamError`，message 带上服务端状态码，
     **绝不**返回空字符串冒充成功
   - 同时**重写该函数的 docstring**（原来的 docstring 写的是 faster-whisper，
     D40 后已失真），并删掉 asr.py 第 120 行那条过时的 "模型需常驻缓存" TODO
6. 把 StreamingAsrSession 的 TODO(P1) 注释改为 TODO(P2)，注明依据 D31
   （P1 用整段上传，流式端点属 P2）。【不要实现它】。
7. 实现 tts.py 的 synthesize()（以及它内部的百炼调用函数）：
   用 SpeechSynthesizer(model=settings.bailian_tts_model, voice=settings.bailian_tts_voice)
   → call(text) 拿二进制音频 → base64 编码 → 组装 VoiceTtsResponse。
   【以 G0-5 实测确认的类名与调用方式为准】。
   instruction 参数若官方支持则透传（settings.bailian_tts_instruction 或 payload.instruction），
   不支持则在注释中说明并忽略。
   记录首包延迟与总耗时到日志。
8. 修改 voice.py：
   - 鉴权依赖由 require_internal_key 改为真实校验签名的 JWT 依赖（见【已知陷阱】第 11 条）
   - 加上传上限校验（或在 services 层做，自行判断并说明）
   - 更新模块 docstring：把"TODO(P1)：语音接口的 URL 路径与鉴权通道尚未定义"
     改为引用 contracts/openapi/python-voice.yaml 与 ADR D31 + 纠正项 C1
     【注意】若 G0-4 已经改过这个 docstring，不要重复改或改回去，先读现状
9. 写 tests/test_voice_asr.py 与 test_voice_tts.py：
   - 【必须 mock 掉 dashscope 与 httpx，不得发真实网络请求、不得消耗额度】
   - 覆盖（云端）：正常识别返回文本、上游失败转 UpstreamError(502)、
     InvalidParameter 转可读提示、超上限转 413、鉴权缺失返回 401
   - 覆盖（本地，D40）：`asr_provider="local"` 走**本地通道**并返回 `provider="sensevoice_local"`；
     `asr_local_base_url` 为空时抛**明确的不可用错误**（不返回空文本）；
     本地服务返回非 200 时转 UpstreamError，message 含服务端状态码；
     请求路径正确拼成 `{base}/v1/audio/transcriptions`（**断言末尾斜杠不会导致双斜杠**）
   - 覆盖（切换）：`asr_fallback_enabled=False` 时**不做**切换（云端失败就报错）；
     `=True` 时按可判定失败切到另一条，且 `is_fallback=True`、`provider` 是**实际使用**的通道
   - 【断言】代码里**没有任何** faster-whisper / funasr / torch 的导入或引用
   - 【断言绝不返回静音/空结果冒充成功】
   - voice.py 的路由测试用 FastAPI TestClient，验证 JWT 依赖生效
10. 跑 pytest，确认原有用例不回归。
11. 若环境允许且已配置真实密钥，做一次【真实端到端手工验证】
    （一段录音 → 识别 → 合成 → 播放），把结果记进报告。
    【这一步不是单测，是人工确认，密钥从环境变量读，验证完不要留下任何音频文件在仓库里】。
    **【D40 另做一项】双通道对照验证**：用同一段录音分别走 `asr_provider="bailian_streaming"`
    与 `"local"`，记录**两条通道各自的**识别文本、耗时、是否成功，填出对照表。
    如果条件允许，**把网线/代理断开**再走一次本地通道，验证"断网仍可用"
    （这是 D40 双通道的核心价值，也是 P4 验收项）。若无法断网，
    至少把本地服务停止后走一次，确认失败是**明确的报错**而不是静默空结果。
12. 撰写执行报告。

【验收标准】
- [ ] _transcribe_via_dashscope 与 _transcribe_local_fallback 均已实现，
      不再抛 NotImplementedYetError
- [ ] ASR 用的是【手动模式】（enable_turn_detection=False + 显式 commit()），
      与 D31 的整段上传形态一致
- [ ] 使用的模型名、音色、接入地址与 G0-5 报告的实测结论【完全一致】
      （报告中给出三方对照：ADR 记录值 / G0-5 实测值 / 代码实际使用值）
- [ ] **云端通道** ASR/TTS 均通过 dashscope 原生 SDK 调用，代码中【无】用 OpenAI 兼容客户端
      调百炼的痕迹；**本地通道**通过 `httpx` 调 G0-7 的独立服务，
      【没有】引入 `openai` 包、【没有】导入 faster-whisper / funasr / torch
- [ ] **【D40】`_transcribe_local_fallback` 已按独立服务形态实现**：
      从 `asr_local_base_url_normalized` 取地址、`httpx` 打 `/v1/audio/transcriptions`、
      返回 `provider="sensevoice_local"`；`asr_local_base_url` 为空时给**明确报错**而非空文本；
      该函数 docstring 已重写，asr.py 中不再出现 "模型需常驻缓存" 之类的 faster-whisper 残留
- [ ] **【D40】自动切换只在 `asr_fallback_enabled=True` 时发生**，只在可判定失败上触发，
      `is_fallback` 与 `provider` 如实反映实际使用的通道
- [ ] TTS 的 model 与 voice 取自 settings，未硬编码；InvalidParameter 有专门的异常转换
- [ ] tts.py 的 synthesize() 已实现，返回真实音频；【代码中无任何生成静音/占位音频的逻辑】
- [ ] transcribe() 的公开签名与分派逻辑未被修改；schemas/voice.py 未被修改
- [ ] voice.py 的鉴权已从 require_internal_key 改为【真实校验签名】的 JWT 依赖，
      且未复用 ws.py 中"只验结构不验签名"的旧逻辑
- [ ] 上传超限返回 http 413 + code 40001；上游失败返回 http 502 + code 50001；
      未实现能力返回 501；【ErrorCode 类未被修改】
- [ ] StreamingAsrSession 保持骨架，TODO 已改为 TODO(P2) 并注明依据 D31
- [ ] 单测全部 mock 外部调用，不发真实网络请求；覆盖上述**云端 / 本地 / 切换**三类场景
- [ ] **【D40】报告中含"双通道对照表"**（同一录音下两条通道的文本、耗时、成功率），
      以及本地通道在**服务不可用**时的报错样例
- [ ] 日志中无密钥、无音频内容、无识别文本全文（附日志样例）
- [ ] config.py、llm.py、ws.py、contracts/**、schemas/voice.py 均未被修改（附 git status）
- [ ] pytest 全部通过（原有 + T0 + T1 + 本任务新增），附输出末尾
- [ ] 报告含"给 T7 的移交说明"：新建的 JWT 依赖放在哪、ws.py 应如何切换过去

【上报条件】
- G0-5 报告缺失、结论不明确，或实测可用的模型名与 ADR/config.py 默认值不同
  （需要改受保护的 config.py）
- **G0-7 报告缺失、本地服务未部署，或 `asr_local_base_url` 未被回填（仍为空）**
- **G0-7 的服务接口形态与本卡假设不符**（例如不是 OpenAI 兼容路径、
  返回体里没有 `text` 字段、要求先做一次热加载/预热调用）
- dashscope SDK 缺少 G0-5 用到的模块或类（版本不匹配）
- 手动模式（enable_turn_detection=False + commit）在实际实现中不工作
- 需要修改 app/schemas/voice.py 才能完成实现（它是受保护文件）
- 无法在不修改 app/core/llm.py 或 app/routers/ws.py 的前提下实现 JWT 鉴权
- 热词 / 上下文 Prompt / ITN 在当前 SDK 版本中无对应参数（记录即可，不算失败，
  但若你判断必须支持则要上报）
- 真实调用产生的费用超出预期，或账号额度不足
- 百炼返回的错误形态与 G0-5 记录的不一致

【执行报告格式】
# T2 执行报告
## 一、结论
## 二、模型名/音色/接入地址的三方对照（ADR 记录 vs G0-5 实测 vs 代码实际使用）
      以及**本地通道的地址与接口三方对照（G0-7 报告 vs .env 实际值 vs 代码实际拼接）**
## 三、ASR 云端通道实现说明（会话生命周期、手动模式、分帧策略、超时保护、事件字段）
## 四、TTS 实现说明（合成方式、首包延迟、instruction 参数处理）
## 五、**本地通道（D40）实现说明**：httpx 调用、格式封装、超时取值与理由、
      未配置时的报错形态、is_fallback 语义、**双通道对照表**
## 六、voice.py 鉴权改造说明（新 JWT 依赖的位置与实现，给 T7 的移交说明）
## 七、错误处理与错误码映射（含 InvalidParameter 的专门处理）
## 八、日志与隐私取舍（记录了什么、刻意不记录什么）
## 九、单测清单与 pytest 结果
## 十、真实端到端手工验证结果（含断网/服务停止场景，若已做）
## 十一、遗留问题、TODO(P2) 清单、需人确认事项
````

---

## T3 · 意图识别实现

````markdown
【任务编号】T3
【智能体角色】AG-PY-CORE（Python 核心）
【驱动者】成员 A
【前置依赖】T0 已合并；G0-5 已确认 JSON Output 与 Tool Calls 能力可用；
            G0-2 已冻结 skills 表为 8 条

【任务目标】
实现 app/core/intent.py 的 classify()，用 LLM 把用户自然语言输入归类为执行意图，
并决定命令模式（plan / goal）与拟用技能。现状：第 86 行抛 NotImplementedYetError，
第 75-81 行已写好实现要点（【先读它，按它做】）。

P1 用 LLM 做意图识别，P4 才换 BERT（ADR §5）。所以这里不要引入任何分类模型，
就是用 LLM + 结构化输出。

【权威依据】
1. ai-python/app/core/intent.py 第 75-81 行的 TODO(P1) 实现要点 —— 【最直接的依据】
2. doc/电子规划/p1/P1落地设计.md —— §5.2（图结构中 intent 节点的位置）、
   §5.3（LLM 调用约定：模型档位、思考模式、JSON Output、解析失败兜底）、§9.2（错误码）
3. doc/架构决策记录.md v1.7 —— D10（qwen3.8-flash / qwen3.8-max 的分工）、
   §2 版本决策理由（非推理类节点显式关闭思考模式）、§5（core/intent.py 的职责：
   意图识别与路由，P1 用 LLM，P4 换 BERT）
4. contracts/openapi/python-internal.yaml —— command_mode 枚举为 plan / goal
5. contracts/ws/events.md §5.5 —— plan 模式下需生成计划并发 plan_review 事件待用户确认
6. G0-5 报告 —— JSON Output 与 Tool Calls 的实测结论、思考模式关闭参数的实测名称
7. 现有代码：app/core/llm.py（受保护，只读复用）、app/schemas/internal.py（AgentConfig / SkillRef）

【已核实的现有接口，必须复用】
intent.py 已有（【不得改签名】，orchestrator.py 在调它）：
- COMMAND_MODES: tuple = ("plan", "goal")
- COMMAND_MODE_DESCRIPTION: dict
- @dataclass IntentResult(command_mode, intent, confidence=0.0,
                          suggested_skills=[], requires_plan_review=False)
- async def classify(input_text, *, agent_config=None, explicit_command_mode=None) -> IntentResult

llm.py 已有（受保护，只读复用）：
- ModelRole = Literal["chat", "reasoning", "vision"]
- build_chat_model(role="chat", *, temperature=0.7, **overrides) -> ChatOpenAI
- get_chat_model(role="chat", *, temperature=0.7) -> ChatOpenAI   # lru_cache 复用实例
- _build_extra_body(role)：reasoning 档传 settings.bailian_enable_thinking，
  【其余档位一律硬传 enable_thinking=False】——思考模式关闭已经实现好了，不要重复做
- 本地兜底：settings.local_llm_enabled 为真且 role=="chat" 时自动切本地 llama.cpp
- 模型名取自 settings.bailian_model / bailian_model_reasoning，【不要在业务代码硬编码模型名】

schemas/internal.py 已有：
- CommandMode = Literal["plan", "goal"]；InputType = Literal["text", "voice"]
- AgentConfig：id / name / role_description / system_prompt / api_key_id / api_key_alias /
  model_name / max_turns(20) / memory_enabled(True) / temperature(0.7) /
  workspace_path / status / skills: list[SkillRef]
- SkillRef：id / skill_code / name

tools/registry.py（T1 完成后）：
- get_tool_registry() -> ToolRegistry
- registry.list_enabled() -> list[ToolSpec]（已过滤 P0/P1 门禁工具）
- registry.assert_invokable(code) -> ToolSpec

【可写路径】
- ai-python/app/core/intent.py
- ai-python/app/core/prompts/（新建目录，存放意图识别的 Prompt 模板）
- ai-python/tests/test_intent.py（新建）
- doc/电子规划/p1/wave1-报告/T3-报告.md（新建）

【禁止改动】
- 不得修改 classify() 的函数签名与 IntentResult 的字段（orchestrator.py 与 T6 依赖它们）
- 不得修改 app/core/llm.py（受保护文件，且思考模式关闭、本地兜底、模型档位都已实现好）
- 不得修改 app/core/config.py（受保护，T0 已处理）
- 不得修改 app/schemas/internal.py 的既有字段。
  【注意】G0-3 已裁决要给 AgentConfig 加 api_key、给 TaskExecuteRequest 加 user_id，
  但那是 T6（Wave 2）的工作，本任务【不要动】，避免与 T6 冲突。
- 不得修改 app/core/orchestrator.py、memory.py、state.py（属 Wave 2 的 T6/T7）
- 不得修改 app/tools/**、app/safety/**（属 AG-PY-TOOL，T1 的范围）
- 不得引入 BERT 或任何需要训练/加载权重的分类模型（那是 P4，ADR §5）
- 不得在意图层执行工具——意图识别只【判断】要做什么，执行是 orchestrator 的事
- 不得新增 ErrorCode 码值

【已知陷阱】
1. 【intent.py 第 77-78 行明确要求】：app.core.llm 依赖 langchain-openai，
   必须在【函数内部】导入，不要在模块顶层 import。
   原因是这个骨架文件要在未安装该依赖时也能被导入（测试与自检会导入它）。
   现有文件顶层没有 import llm，保持这个状态。
2. 模型档位选择：意图分类是轻量任务，用 build_chat_model("chat")
   （= settings.bailian_model = qwen3.8-flash）。
   【不要】默认用 reasoning 档——intent.py 第 76 行写的是"优先用小模型做结构化输出，
   复杂多步输入再升级到 reasoning 档"。所以要有升级判断逻辑：
   简单输入用 chat，检测到多步骤/多意图时才用 reasoning。
   判断依据要写清楚（如输入长度、是否含多个动词、是否含"然后/接着/再"等序列词）。
3. 思考模式不需要你管——llm.py 的 _build_extra_body 已对非 reasoning 档硬关闭。
   不要在意图层再传一遍 enable_thinking，会重复且可能冲突。
4. temperature 建议用较低值（0.0~0.3）——意图分类要稳定可复现，
   不要用 llm.py 的默认 0.7。通过 build_chat_model("chat", temperature=0.1) 传。
   注意 get_chat_model 有 lru_cache，不同 temperature 会得到不同缓存实例，这是预期行为。
5. 结构化输出：G0-5 已验证百炼支持 JSON Output。用 langchain 的
   model.with_structured_output(schema) 是首选（它能直接返回 pydantic 对象）。
   【但要先确认 langchain-openai 的版本支持 with_structured_output 且百炼兼容】——
   若不支持或返回异常，退化为「在 Prompt 里要求只返回 JSON + 手动 json.loads + 容错解析」。
   在报告里说明用了哪种方式。
6. 【解析失败兜底是硬要求】（P1落地设计 §5.3）：LLM 返回的不是合法 JSON 时，
   重试 1 次（可以在 Prompt 里附上"上次输出不合法"的提示）；
   仍失败则【降级为纯问答分支】——即 command_mode="goal"、intent="chitchat" 或
   类似的直接回答意图、suggested_skills=[]、confidence 给一个低值。
   【绝不】抛异常中断整个链路，也【绝不】伪造一个高置信度的意图。
7. 【intent.py 第 80-81 行明确要求】：suggested_skills 必须落在
   agent_config.skills 与 registry 的【交集】内，且经 sandbox_guard 过滤掉
   P0/P1 禁用工具。实现方式：
   - 取 registry.list_enabled() 的 code 集合（已过滤门禁）
   - 若 agent_config 非空，取 {s.skill_code for s in agent_config.skills}
   - 交集作为【允许 LLM 选择的候选集】，写进 Prompt 里约束模型只能从中选
   - 模型返回后【再过滤一次】（防止模型编造不存在的技能名）
   这个双重过滤很重要：只靠 Prompt 约束不可靠，模型会幻觉出不存在的工具。
8. explicit_command_mode 非空时【不再做自然语言判断】（现有代码第 83-85 行已注明），
   直接用 Java 指定的模式。但 suggested_skills 仍需要计算——
   技能选择与命令模式是两件事。现有骨架在 explicit 分支只是 logger.debug 然后
   继续往下走到 raise，实现时要保留"显式模式优先"这个语义。
9. plan 模式的判定要与前端计划确认弹窗联动（intent.py 第 79 行 + events.md §5.5）：
   requires_plan_review 应为 True 当且仅当 command_mode == "plan"。
   【注意】P1 阶段 plan_review 事件的实际推送属 Wave 2 的 T6/T7，
   本任务只需正确设置这个标志位，不要自己去推 WS 事件。
10. confidence 的取值要有依据，不要随便填。若用 with_structured_output
    可以让模型自评置信度，但要注明"模型自评，仅供参考"；
    若走 JSON 解析路径，可以根据解析成功与否、技能是否命中候选集来给分。
    在报告里说明你的取值策略。
11. agent_config 可能为 None（函数签名允许）。此时技能候选集就只用
    registry.list_enabled()，不要抛 AttributeError。
12. 输入可能来自 ASR 转写，会有口语化、无标点、同音字错误。
    Prompt 里要提示模型这一点，提高鲁棒性。
13. 不要在 Prompt 里泄露 system_prompt 之外的敏感配置。
    agent_config.system_prompt 可以用（它本来就是给 LLM 的），
    但 api_key_id / api_key_alias / workspace_path 这些【不要】塞进意图识别的 Prompt。
14. 意图标签的取值集合要【固定且有限】，并在代码里定义为常量（如 INTENT_LABELS）。
    建议至少覆盖：file_query（查文件）、file_read（读文件内容）、file_write（写文件）、
    web_query（联网查资料）、system_query（系统状态）、chitchat（闲聊/直接问答）、
    complex_task（需多步规划 → plan 模式）。
    具体标签集你可以根据 6 个工具的能力设计，但必须【写死成常量并在报告里列出】，
    不能让模型自由发挥——否则下游 orchestrator 无法路由。

【动作】
1. 读 intent.py 全文（尤其第 75-81 行的实现要点）、llm.py 全文、
   schemas/internal.py 的 AgentConfig/SkillRef、G0-5 报告的 LLM 验证部分。
2. 读 T1 报告，确认 registry.list_enabled() 在 6 个工具就位后的实际返回。
   若 T1 尚未完成，用 registry 的现有 5 条 ToolSpec 先开发，
   但要在报告里注明"技能候选集依赖 T1 补齐 web_search/web_scrape/system_monitor"。
3. 定义 INTENT_LABELS 常量与其语义说明（每个标签对应哪类工具/是否需 plan 模式）。
4. 新建 app/core/prompts/intent.py（或 .txt / .md，自行选择并说明），
   编写意图识别 Prompt 模板，包含：
   - 任务说明（把用户输入归类为固定标签集之一）
   - 可用技能候选集（运行时注入，不是硬编码）
   - 输入可能来自语音转写的提示
   - 输出格式要求（严格 JSON，字段名与类型）
   - 命令模式判定规则（什么情况该用 plan）
5. 实现一个内部的 pydantic 模型（如 IntentLLMOutput）用于结构化输出解析，
   字段：intent / command_mode / confidence / suggested_skills / reasoning(可选)。
6. 实现 classify()：
   - explicit_command_mode 非空 → 采用它，跳过模式的自然语言判断
   - 计算技能候选集（registry.list_enabled() ∩ agent_config.skills，双重过滤）
   - 判断输入复杂度，选 chat 或 reasoning 档
   - 【函数内部】导入 llm，用 build_chat_model(role, temperature=低值)
   - 调 LLM 拿结构化输出
   - 解析失败 → 重试 1 次 → 仍失败则降级为纯问答分支（不抛异常）
   - 对返回的 suggested_skills 再过滤一次候选集
   - requires_plan_review = (command_mode == "plan")
   - 返回 IntentResult
   - 全程记录日志：输入长度（不记全文）、选用档位、命中标签、置信度、
     候选技能数、是否走了降级
7. 上游 LLM 调用彻底失败（网络/额度/密钥）时抛 UpstreamError(50001, http 502)
   （T1 已在 common.py 新增该异常类）。
   密钥缺失时 settings.require_dashscope_key() 会抛 RuntimeError，
   考虑是否要转成更可读的错误——但不要吞掉它。
8. 写 tests/test_intent.py，【必须 mock 掉 LLM 调用，不发真实请求、不消耗额度】：
   - "帮我看看桌面上有哪些PDF文件" → intent=file_query，
     suggested_skills 含 file_search，command_mode=goal
   - 闲聊类输入 → intent=chitchat，suggested_skills=[]
   - 多步骤输入（如"先找出所有PDF，然后逐个总结，最后汇总成一份报告"）
     → command_mode=plan 且 requires_plan_review=True
   - explicit_command_mode="plan" 时不做自然语言判断，直接采用
   - agent_config=None 时不抛异常，候选集退化为 registry.list_enabled()
   - 模型返回非法 JSON → 重试 1 次 → 仍失败则降级，不抛异常，confidence 为低值
   - 模型幻觉出候选集外的技能名 → 被过滤掉
   - 模型返回被门禁禁用的 code_exec → 被过滤掉（因为候选集来自 list_enabled()）
   - 上游调用失败 → 抛 UpstreamError
9. 跑 pytest，确认原有用例不回归。
10. 若环境允许且已配置密钥，做一次真实调用的手工验证（几条典型输入），
    把实际返回记进报告。【这属人工确认，不是单测】。
11. 撰写执行报告。

【验收标准】
- [ ] classify() 已实现，不再抛 NotImplementedYetError
- [ ] classify() 的签名与 IntentResult 的字段【均未改动】
- [ ] app/core/llm.py 与 app/core/config.py 【未被修改】（附 git status）
- [ ] langchain-openai 的导入在【函数内部】，模块顶层无该导入
      （验证方式：在未安装 langchain-openai 的环境下 import app.core.intent 不报错）
- [ ] 意图标签集已定义为常量，报告中列出全部标签及其语义
- [ ] 模型档位：默认 chat，仅复杂输入升级 reasoning；判断依据已在代码与报告中说明
- [ ] temperature 用低值（≤0.3），未使用 llm.py 的默认 0.7
- [ ] 未在意图层重复传 enable_thinking（llm.py 已处理）
- [ ] suggested_skills 经过【双重过滤】（Prompt 约束 + 返回后再过滤），
      且有单测证明幻觉技能名与被禁工具都会被剔除
- [ ] 解析失败兜底：重试 1 次后降级为纯问答分支，【不抛异常、不伪造高置信度】，
      有单测覆盖
- [ ] explicit_command_mode 非空时优先采用，有单测覆盖
- [ ] agent_config=None 时不抛异常，有单测覆盖
- [ ] requires_plan_review == (command_mode == "plan")，有单测覆盖
- [ ] 上游失败抛 UpstreamError(50001, 502)；【未新增 ErrorCode 码值】
- [ ] Prompt 中不含 api_key_id / api_key_alias / workspace_path 等敏感配置
- [ ] 日志不记录用户输入全文（只记长度或摘要）
- [ ] 单测全部 mock LLM，不发真实请求；pytest 全部通过（原有 + T0 + T1 + T2 + 本任务）
- [ ] 未修改 orchestrator.py / memory.py / state.py / schemas/internal.py /
      app/tools/** / app/safety/**（附 git status）

【上报条件】
- langchain-openai 的当前版本不支持 with_structured_output，或与百炼不兼容，
  且手动 JSON 解析路径也无法稳定工作
- G0-5 报告显示 JSON Output 能力不可用（那会动摇本任务的实现方式）
- 需要修改 llm.py 才能传入必要参数（受保护文件）
- 需要修改 AgentConfig / SkillRef 的字段才能完成技能候选集计算
- registry.list_enabled() 的实际返回与 G0-2 冻结的 skills 清单不一致
- 意图标签集的设计需要与前端/orchestrator 约定但无既有依据
  （例如前端要按标签显示不同 UI）
- 复杂度判断（chat vs reasoning 升级）的规则无法从现有文档推导，需要人拍板

【执行报告格式】
# T3 执行报告
## 一、结论
## 二、意图标签集设计（标签 → 语义 → 对应工具 → 是否触发 plan 模式）
## 三、Prompt 模板全文与设计考量
## 四、结构化输出的实现方式（with_structured_output or 手动解析）与选择理由
## 五、模型档位升级判断规则（chat → reasoning 的触发条件）
## 六、技能候选集的双重过滤实现
## 七、解析失败降级策略与 confidence 取值策略
## 八、单测清单与 pytest 结果
## 九、真实调用手工验证结果（若已做，附几条典型输入的实际返回）
## 十、给 T6（编排层）的接口说明：IntentResult 各字段的语义与消费方式
## 十一、遗留问题与需人确认事项
````

---

## T4 · Java 的 agent / task 模块 + 邮箱验证码通道

````markdown
【任务编号】T4
【智能体角色】AG-JAVA（Java 后端）
【驱动者】成员 B
【前置依赖】G0-1 已完成（pom.xml 版本已修、mvn compile 已通过）；
            G0-2 已完成（17 表已真实导入）；G0-3 已完成（AgentConfig 的 api_key 字段、
            TaskExecuteRequest 的 user_id 字段已写入契约）

【任务目标】
把 agent 与 task 两个模块从空壳（各 20-35 行）实现为可用接口，并给 auth 模块补上
QQ 邮箱 SMTP 真实发信通道。这是 P1 语音闭环里 Java 侧的全部工作：
前端建任务 → Java 落库并转调 Python → Python 执行 → 回调 Java 落库 → Java 读 Redis 供前端查状态。

【权威依据】
1. contracts/openapi/java-api.yaml —— 【接口唯一真源】。
   本任务涉及的路径：/api/v1/agents（GET/POST）、/api/v1/agents/{agent_id}（GET/PUT/DELETE）、
   /api/v1/agents/{agent_id}/start、/stop、/restore、/api/v1/agents/trash、
   /api/v1/agents/status、/api/v1/tasks（GET/POST）、/api/v1/tasks/{task_id}（GET）、
   /api/v1/tasks/{task_id}/execute、/confirm、/stop、/retry、/input、
   /api/v1/auth/send-code
2. contracts/openapi/python-internal.yaml —— Java 转调 Python 的 5 个入口，
   以及 G0-3 补入的 AgentConfig.api_key 与 TaskExecuteRequest.user_id
3. database/schema.sql —— agent_configs / tasks / task_steps / task_snapshots /
   api_keys / verification_codes 表的字段定义
4. doc/架构决策记录.md v1.7 —— D1（回调统一入口）、D2/R2/R3（Java 直连 Redis 取状态，
   不调 Python）、D4（私有记忆 Java 只读+软删）、D5/D39（命名规范与 kebab-case 例外）、
   D22（验证码形态：6 位数字、5 分钟过期、按 scene 各 5 次/天、仅 +86、
   【不保留回显验证码的调试接口】）、D38（邮箱通道 P1、短信通道 P3）、
   §5 Java 侧 13 模块职责表、§6 Redis 键规范、§7 命名规范、
   §13 风险（Spring Boot 4 的 Jakarta EE 11 陷阱）
5. doc/电子规划/p1/P1落地设计.md —— §6.2（Redis 键与字段）、§7.1（Java 侧 P1 范围）、
   §7.2（API Key 与 user_id 的传递）、§9.1（冻结错误码表）
6. 【模板】backend-java/src/main/java/com/verbot/auth/ —— 这是唯一写满逻辑的模块，
   Entity / Mapper / Service / ServiceImpl / Controller / DTO 的分层与写法照它抄。
   特别是 VerificationCodeServiceImpl（175 行）已实现验证码的全部安全约束。

【已核实的现有资产，必须复用，不要重复造】
common/api/：
- ApiResponse<T>（85 行）—— 统一响应体 {code, message, data}
- PageResult<T>（83 行）—— 分页 {records, total, page, size}
- ResultCode（74 行）—— 【13 个冻结错误码，不得增删语义】：
  SUCCESS(200)、PARAM_INVALID(40001)、CODE_INVALID(40002)、PHONE_FORMAT_ERROR(40003)、
  UNAUTHORIZED(40101)、FORBIDDEN(40301)、NOT_FOUND(40401)、AGENT_NOT_FOUND(40402)、
  ACCOUNT_EXISTS(40901)、PHONE_REGISTERED(40902)、EMAIL_BOUND(40903)、
  TOO_MANY_REQUESTS(42901)、INTERNAL_ERROR(50001)
common/config/：
- JacksonConfig —— 已配置全局 SNAKE_CASE 输出（所以 Java 类内字段保持 camelCase，
  【不要】为了对外格式把字段写成下划线）
- SaTokenConfig —— Sa-Token 鉴权配置与放行清单（/health 已放行）
- RedisConfig —— RedisTemplate 已配置好，直接注入使用
- CryptoConfig —— AES 与 BCrypt(cost=10) 的 Bean
- CorsConfig、InternalKeyConfig
common/exception/：BusinessException、GlobalExceptionHandler（134 行，已覆盖统一异常转响应体）
common/security/：InternalKeyInterceptor（88 行，含常量时间比较，防时序侧信道）
common/util/：HashUtils（SHA-256）
auth/：完整实现，含 User Entity(192 行)、VerificationCode Entity(169 行)、
  UserMapper、VerificationCodeMapper、AuthService/Impl、
  VerificationCodeService/Impl、6 个 request DTO、4 个 response DTO、
  TargetType 与 VerificationScene 两个枚举
callback/：DTO 已齐（CallbackConversationRequest 101 行、CallbackOutputRequest 100 行、
  CallbackNotificationRequest 88 行、CallbackMemoryRequest 53 行），
  CallbackController(111 行) 与 CallbackServiceImpl(78 行) 部分实现
  【callback 的完整落库属 Wave 2 的 T9，本任务不做】

【可写路径】
- backend-java/src/main/java/com/verbot/agent/**
- backend-java/src/main/java/com/verbot/task/**
- backend-java/src/main/java/com/verbot/auth/service/（【仅限】新增邮箱发信实现，
  如新建 EmailSender / SmtpEmailService 之类的类；不得改动既有验证码安全约束）
- backend-java/src/main/resources/mapper/（MyBatis XML，若采用 XML 方式）
- backend-java/src/main/resources/application.yml 与 application-dev.yml
  （【仅限】新增邮箱 SMTP 配置项，不得改动既有配置）
- backend-java/src/test/java/com/verbot/agent/、task/（新建测试）
- doc/电子规划/p1/wave1-报告/T4-报告.md（新建）

【禁止改动】
- 不得修改 common/** 下任何文件（含 ResultCode、ApiResponse、PageResult、
  GlobalExceptionHandler、各 Config、InternalKeyInterceptor、HashUtils）
- 不得修改 auth/ 下既有的 Entity、Mapper、Controller、DTO、枚举，
  以及 VerificationCodeServiceImpl 的【安全约束逻辑】
  （SHA-256 摘要存储、5 分钟过期、5 次失败作废、按 scene 各 5 次/天、仅 +86）。
  只允许【新增】发信通道实现类。
- 不得修改 callback/**（属 Wave 2 的 T9）
- 不得修改 pom.xml（G0-1 已定稿；若缺依赖，上报）
- 不得实现 output / notification / search / skill / conversation / memory 六个模块
  （属 W2 的 P2 段，见 ADR §9.3）
- 【不得新增任何 WebSocket 端点】（D3/R5：Java 侧不提供 WS，唯一 WS 入口在 Python 8000）
- 【不得实现"Java 调 Python 获取 Agent 状态"的接口】（D2/R2 已明确删除该接口，
  状态一律由 Java 直连 Redis 读取）
- 【不得创建 agent_states 表或对应 Entity】（R7 已删除该表）
- 【不得实现"回显验证码的调试接口"】（D22 明令禁止。邮箱通道提前到 P1
  不等于放开这条——不要因为"方便测试"就加一个返回验证码的接口）
- 不得新增 ResultCode 枚举值（错误码已冻结且与 Python 侧共用）
- 不得把 QQ 邮箱授权码写入 application.yml 或任何入库文件，一律从环境变量读
  （参照 ADR §13 对 DASHSCOPE_API_KEY 的同等要求）
- 不得改动 contracts/**（属 AG-ARCH；若发现契约与 schema.sql 冲突，上报）

【已知陷阱】
1. 【Spring Boot 4 陷阱】Boot 4 换代为 Jakarta EE 11（Tomcat 11 + Hibernate ORM 7）。
   网上绝大多数教程是 Boot 3 写法。所有 import 必须是 jakarta.*，
   不能是 javax.*。ADR §13 把这条列为 B 的主要风险。
   照抄 auth/ 模块的 import 就不会错——它已经是 Boot 4 写法。
2. Web starter 是 spring-boot-starter-webmvc（不是 Boot 3 的 -web），
   pom.xml 里已正确，不要"修正"。
3. MyBatis-Plus 用的是 mybatis-plus-spring-boot4-starter 3.5.17（G0-1 已修）。
   注意 Boot 4 对应的 MyBatis-Plus 版本，网上搜到的 3.5.x 教程多是 Boot 3 的，
   包名与注解可能有差异，以实际能编译通过为准。
4. Java 类内字段【保持 camelCase】，对外 snake_case 由 JacksonConfig 全局映射。
   不要手动加 @JsonProperty("agent_id") 之类的注解，那是重复劳动且容易漏。
5. API 路径：多词段用 kebab-case 是【被承认的例外】（D39），
   如 /api/v1/auth/send-code、/api/v1/agents/{agent_id}/start。
   但 JSON 字段、Redis 键、表列名【严格 snake_case】。
   路径参数用带资源名形式：{agent_id}、{task_id}，不用裸 {id}。
6. 【API Key 下发是本任务最关键也最容易出错的一点】（P1落地设计 §7.2）：
   Java 调 Python 的 /api/v1/agents/{agent_id}/start 与 /api/v1/tasks/execute 时，
   请求体里的 agent_config 必须带上【解密后的】api_key 字段。
   - api_keys 表存的是 AES-256 密文，用 CryptoConfig 提供的 Bean 解密
   - 解密后的明文只在内存中短暂存在，【不落盘、不写日志、不返回前端】
   - 前端查 Agent 详情时只能看到掩码（如 sk-***...xyz），
     这条在 ADR §5 与 P2 阶段规划里都强调过
   - 传给 Python 走 localhost，带 X-Internal-Key（内部通道）
   - 【不要】新建 /api/v1/api_keys/{key_id}/decrypt 这类端点
     （N1 已裁决：多一个端点等于多一个密钥泄漏面）
7. TaskExecuteRequest 必须带 user_id（G0-3 已写入契约）。
   Python 侧用它做记忆隔离与 Redis 键构造，且 ADR §5 铁律 3 说明
   "Python 信任 Java 传入的 user_id，不再校验 Token"——所以这个字段必传。
   user_id 从 Sa-Token 的当前登录用户取，【不要】让前端传。
8. GET /api/v1/agents/status 要【直连 Redis】读 agent:status:{user_id}:{agent_id}
   （Hash 类型，字段 status / task_id / message / agent_name / updated_at）。
   user_id 从当前登录态取，只能读自己的 Agent 状态。
   心跳 TTL 约 30 秒（ADR §6）。
   【不要】去查 MySQL 的 agent_configs.status——那是持久状态（仅启停时由 Java 写），
   实时状态在 Redis。两者的区别见 ADR §6 数据归属表。
9. Agent 软删除与回收站：agent_configs 有 is_deleted 与 expire_at 两个字段，
   宽限期 2 天（安全沙箱设计 §11 第 4 条）。DELETE 是软删，
   /api/v1/agents/trash 列回收站，/{agent_id}/restore 恢复。
   注意 outputs.agent_id 是 NOT NULL 且外键 ON DELETE CASCADE（ADR §15 第 1 条已裁决），
   所以【物理清除】Agent 时其产出记录会级联删除——这是已知副作用，不要试图绕过。
10. 任务状态流转要与 Python 侧的五态一致（idle/running/waiting_input/error/done，
    见 P1落地设计 §6.1）。但注意 tasks 表的状态枚举可能与之不同，
    【以 schema.sql 的实际定义为准】，并在报告里列出映射关系。
11. 邮箱 SMTP：QQ 邮箱需要【授权码】而不是登录密码，SMTP 服务器 smtp.qq.com，
    端口 465(SSL) 或 587(TLS)。依赖 spring-boot-starter-mail ——
    【该依赖已由 G0-1 补入 pom.xml】（2026-10-01 核实原 pom 中缺失，
    若此处不补则本任务会卡死形成流程死锁）。
    先读 G0-1 报告的「给 T4 的移交说明」确认实际解析出的版本与 Jakarta Mail 包名形态，
    再开始写发信实现。若发现 pom.xml 里仍然没有该依赖，【停止并上报】——
    说明 G0-1 没做完，不要自己改 pom.xml。
12. VerificationCodeServiceImpl 已经实现了验证码的生成、哈希存储、过期、
    次数限制、场景隔离。本任务【只需要】把"生成验证码之后怎么发出去"这一步接上真实通道。
    先读它，找到发信的抽象点（可能是个接口或一个 TODO），
    然后新增实现类。【不要重写它的校验逻辑】。
13. TargetType 枚举应该已经区分了 PHONE / EMAIL。邮箱通道只处理 EMAIL 分支，
    PHONE 分支保持"未实现"状态（D38：短信通道属 P3），
    但要返回明确的错误而不是静默成功——参照 Python 侧的 NotImplementedYetError 思路，
    Java 侧可以抛 BusinessException 或返回一个明确的"短信通道 P3 开放"提示。
14. 单测：Boot 4 的测试用 spring-boot-starter-test（pom 已有）。
    涉及 Redis 与 MySQL 的测试要用 @SpringBootTest + 测试容器或 mock，
    【不要在单测里连生产库】。发邮件必须 mock，
    【不得在单测里真实发信】（会触发 QQ 邮箱频率限制且污染收件箱）。

【动作】
第一部分：agent 模块
1. 读 auth/ 模块的完整分层写法作为模板，读 schema.sql 的 agent_configs 表定义，
   读 java-api.yaml 的 /api/v1/agents* 全部路径与 schema。
2. 建 Agent Entity（对应 agent_configs 表，字段 camelCase，
   用 MyBatis-Plus 注解映射表名与主键策略）。
   llm_config / tools 这类 JSON 列的处理方式：先看 schema.sql 里它们是 JSON 类型
   还是拆成了独立字段/关联表（agent_skills 表存在，说明技能是拆表的）。
   按实际 schema 来，不要假设。
3. 建 AgentMapper（继承 BaseMapper）+ 必要的自定义查询。
4. 建 DTO：request（创建/更新）与 response（列表项/详情/掩码后的 api_key）。
   【response 里的 api_key 一律返回掩码】，绝不返回明文或密文。
5. 建 AgentService 接口 + AgentServiceImpl：
   - 列表（分页 + 按状态筛选 + 排除已软删）、详情、创建、更新、软删除、
     回收站列表、恢复
   - 启停：写 agent_configs.status（持久状态），并调 Python 的
     /api/v1/agents/{agent_id}/start 或 /stop（带 X-Internal-Key，
     请求体含 user_id + agent_config + 解密后的 api_key）
   - 实时状态查询：直连 Redis 读 agent:status:{user_id}:{agent_id}
   - 【所有查询强制带 user_id 过滤】，防止越权访问他人 Agent（安全沙箱设计 §6）
6. 建 AgentController，路径与 java-api.yaml 严格一致，返回 ApiResponse / PageResult。

第二部分：task 模块
7. 同样流程建 Task / TaskStep / TaskSnapshot 三个 Entity（按 schema.sql）。
8. 建 TaskService + Impl：
   - 任务 CRUD（列表分页 + 详情含步骤）
   - execute：落库任务与初始步骤 → 调 Python 的 POST /api/v1/tasks/execute
     （请求体按契约：task_id / agent_id / agent_config（含 api_key）/ input_text /
      command_mode / workspace_path / user_id）
   - confirm / stop / retry / input：分别转调 Python 对应入口
   - 调 Python 全部走 localhost + X-Internal-Key
9. 建 TaskController。
10. 【注意】Python 侧的 orchestrator 在 Wave 2（T6）才实现，
    所以本任务调用 Python 时对方可能返回 501。这是预期的。
    要把"转调 Python"这一步做成可测的（用 mock 或 WireMock），
    不要因为它现在返回 501 就跳过或写死假数据。

第三部分：邮箱验证码通道（D38）
11. 读 G0-1 报告的移交说明确认 mail starter 已就位；若未就位则【停止并上报】。
12. 读 auth/service/VerificationCodeServiceImpl.java（175 行），
    找到发信的抽象点与 TargetType 的分支处理。
13. 新增 EmailSender（或类似命名）实现类：
    - SMTP 配置从 application.yml 读（host / port / username / 授权码占位），
      授权码实际值从环境变量注入，yml 里只写 ${VERBOT_MAIL_AUTH_CODE:} 这类占位
    - 发信内容：验证码 6 位数字、5 分钟有效、以及一句安全提示
      （不要在邮件里写"如果有人索取请勿提供"之外的多余内容）
    - 【邮件正文与日志中都不得出现除验证码本身以外的敏感信息】，
      且日志里不要记录收件人完整邮箱（做掩码，如 a***@qq.com）
    - 发送失败要有明确异常与重试策略（简单重试 1 次即可，
      正式的队列化属 P3 的 Redis Stream）
14. 在 application.yml 与 application-dev.yml 补 SMTP 配置段（只新增，不改既有）。
15. PHONE 分支：保持未实现，但返回明确提示（见【已知陷阱】第 13 条）。
    【绝不】实现"把短信验证码打印到日志或返回给前端"这类调试后门（D22 明令禁止）。

第四部分：测试与验证
16. 写 agent 与 task 模块的单测/集成测试：
    - CRUD 正常路径
    - 越权访问他人 Agent → 403 或 404（按契约）
    - 无 Token → 401
    - 软删除后进回收站、可恢复
    - Redis 状态读取（用 mock 或嵌入式 Redis）
    - 调 Python 的请求体结构正确（断言含 user_id 与 agent_config.api_key）
    - api_key 在任何响应与日志中都是掩码
    - 邮箱发信 mock 测试：正常发送、发送失败重试、PHONE 分支返回未实现提示
17. mvn compile 与 mvn test 通过；mvn spring-boot:run 启动后用 curl/Postman
    实际走一遍：登录拿 Token → 创建 Agent → 查列表 → 启动 Agent →
    查实时状态 → 建任务 → execute（此时 Python 可能 501，记录即可）。
18. 撰写执行报告。

【验收标准】
- [ ] agent 模块：Entity / Mapper / DTO / Service / ServiceImpl / Controller 齐备，
      覆盖 java-api.yaml 中全部 /api/v1/agents* 路径
- [ ] task 模块：同上，覆盖全部 /api/v1/tasks* 路径
- [ ] GET /api/v1/agents/status 【直连 Redis】读取，未调用 Python、未查 agent_configs.status
- [ ] 代码中【无】任何 WebSocket 端点、【无】agent_states 表或 Entity
- [ ] 调 Python 的请求体含 user_id 与 agent_config.api_key（解密后明文），
      且走 X-Internal-Key + localhost
- [ ] api_key 的明文【不出现在】任何响应体、日志、异常消息中；
      前端可见的只有掩码（附实际响应 JSON 与日志样例证明）
- [ ] 所有查询强制带 user_id 过滤，越权访问被拒（有测试覆盖）
- [ ] 软删除 + 回收站（2 天宽限）+ 恢复 三个动作均可用
- [ ] QQ 邮箱 SMTP 通道可用：能真实发出验证码邮件，
      verification_codes 表落库的是 SHA-256 摘要而非明文
- [ ] 既有验证码安全约束【未被改动】（5 分钟过期、5 次失败作废、
      按 scene 各 5 次/天、仅 +86），附 VerificationCodeServiceImpl 的 git diff 证明无改动
- [ ] PHONE 分支返回明确的"未实现/P3 开放"提示，【且无任何回显验证码的调试接口】
- [ ] 邮箱授权码只在环境变量中，application*.yml 里只有占位符
- [ ] ResultCode 枚举【未被修改】；common/** 与 auth/ 既有文件【未被修改】
      （附 git status 与 git diff）
- [ ] pom.xml 【未被修改】（若缺 mail 依赖则已上报）
- [ ] 所有 import 使用 jakarta.* 而非 javax.*
- [ ] Java 类内字段为 camelCase，对外输出经 Jackson 自动转 snake_case
      （附一个实际响应 JSON 证明）
- [ ] mvn compile、mvn test、mvn spring-boot:run 全部通过；
      手工走通"登录→建 Agent→启动→查状态→建任务→execute"链路（附实际请求响应）
- [ ] callback/** 未被修改（属 T9）
- [ ] 未实现 output/notification/search/skill/conversation/memory 六个模块

【上报条件】
- pom.xml 缺少 spring-boot-starter-mail 或其他必需依赖
- java-api.yaml 与 schema.sql 对同一字段的定义冲突（如类型、是否可空、枚举取值）
- java-api.yaml 中某个 /api/v1/agents* 或 /tasks* 路径的请求体/响应体仍是 TODO 未定义
  （说明 G0-3 没做完）
- agent_configs 表缺少启动 Agent 所必需的字段（如无法定位到 api_keys 的外键）
- CryptoConfig 提供的 AES Bean 无法解密 api_keys 表的既有密文
  （或表里还没有任何数据可供验证）
- Sa-Token 的当前登录用户 ID 获取方式与 auth/ 模块的既有实现不一致
- MyBatis-Plus 3.5.17 在 Boot 4 下有无法解决的兼容问题
- 需要新增 ResultCode 枚举值才能表达某个错误场景
- QQ 邮箱授权码无法获取，或 SMTP 连接被拒（需人提供凭据）
- Python 侧的 /api/v1/tasks/execute 等入口返回的结构与契约不符（那是 T6 的问题，记录并上报）

【执行报告格式】
# T4 执行报告
## 一、结论
## 二、agent 模块实现说明（分层清单、Redis 直读实现、软删除与回收站）
## 三、task 模块实现说明（状态流转、与 tasks 表枚举的映射关系）
## 四、API Key 解密与下发的实现（含"明文不落盘不写日志"的具体措施与证据）
## 五、邮箱 SMTP 通道实现（配置项、授权码注入方式、失败重试、日志脱敏）
## 六、PHONE 分支的处理方式
## 七、越权防护实现（user_id 强制过滤的落点）
## 八、测试清单与 mvn test 结果
## 九、手工端到端验证的实际请求与响应（含 api_key 掩码证据）
## 十、给 T6/T7/T9 的接口说明：Python 侧会收到什么、回调会打到哪
## 十一、遗留问题与需人确认事项
````

---

## T5 · 演示数据、Redis 键落地与环境自检脚本

````markdown
【任务编号】T5
【智能体角色】AG-INFRA（环境与数据）
【驱动者】成员 C
【前置依赖】G0-2 已完成（17 表已导入、skills 已冻结为 8 条）；T0 已合并
            （需要它新增的配置项名称来写 .env.example 占位）

【任务目标】
三件事：
(a) 让 P1 的标志性演示"帮我看看桌面上有哪些 PDF 文件"能通过沙箱白名单——
    靠【配置演示 Agent 的 workspace_path】实现，不是靠放宽白名单。
(b) 把 ADR §6 的 Redis 四键规范落成可验证的脚本，并核对 Python 侧写入的字段名。
(c) 补齐 .env.example 的 4 个新变量占位，并产出 P1 的一键自检脚本。

【权威依据】
1. doc/架构决策记录.md v1.7 —— §6 数据归属与 Redis 键规范（含 v1.6 回填的
   session:global 类型为 **List**）、D2/R3（Java 直连 Redis）、D16（产出落盘 output/）、
   D22（验证码形态）、D38（邮箱通道 P1）、§11.3（三处白名单根）、纠正项 C2/C4
2. doc/安全沙箱设计.md v2.0 —— §3.1（三处根：workspace_path / %TEMP%/verbot/ / output/，
   以及"禁止读取其他用户目录"）、§6（多用户数据隔离）
3. doc/电子规划/p1/P1落地设计.md —— §6.2（Redis 键的类型、字段、TTL）、
   §十（.env 需新增的 4 个变量）、§1.2（S1-S12 安全用例）
4. database/schema.sql —— users / agent_configs / api_keys / user_settings 表定义
5. database/seed.sql —— G0-2 已冻结为 8 条 skills
6. ai-python/app/core/config.py（T0 之后）—— 新配置项的确切名称
7. ai-python/.env.example —— 现有占位的行文风格
8. scripts/dev.ps1、scripts/docker-compose.yml、scripts/verify-db.ps1（G0-2 产出）

【已裁决，直接采用】
- 纠正项 C2：~/Desktop、~/Documents、~/Downloads 【不进全局白名单】。
  《P1_AI原型阶段规划.docx》§3.4 把它们列为 ALLOWED_PATHS 是【错误】的
  （违反安全沙箱设计 §3.1"禁止读取其他用户目录"），那份文档已降级 L3 无效力。
  正确做法：把演示 Agent 的 agent_configs.workspace_path 指向可演示目录。
- 纠正项 C4：Redis 的 session:global:{user_id} 类型为 **List**（不是 Hash）。
  ADR §6 已在 v1.6 回填。该键 P1 【不启用】（D33 推 P3 后期）。
- D38：QQ 邮箱 SMTP 通道在 P1，阿里云短信通道在 P3。

【可写路径】
- database/seed.sql（【仅限】新增演示用户 / 演示 Agent / 演示 api_key / 演示 user_settings
  的种子数据段落，以及对应的注释；不得改动 G0-2 已冻结的 skills 段落）
- scripts/verify-redis.ps1（新建）
- scripts/verify-p1-env.ps1（新建，P1 环境一键自检）
- ai-python/.env.example（【仅限】新增占位与注释，不得改既有条目）
- doc/电子规划/p1/wave1-报告/T5-报告.md（新建）

【禁止改动】
- 不得修改 database/schema.sql（表结构变更需走 ADR + 三处同改流程，本任务不涉及）
- 不得修改 seed.sql 中 G0-2 已冻结的 skills 插入段落（8 条记录与 phase 值）
- 不得修改 ai-python/app/** 下任何文件（含 config.py，那是 T0/AG-PY-CORE 的范围）
- 不得修改 ai-python/environment.yml（G0-6 的范围）
- 不得修改 scripts/docker-compose.yml 的服务定义、端口、镜像
- 不得修改 scripts/dev.ps1（G0-2 已确认它实现完整可用）
- 不得修改 contracts/**、backend-java/**、frontend/**
- 【绝对禁止】在 seed.sql 或 .env.example 中写入任何真实密钥、真实邮箱授权码、
  真实可用的弱口令明文。演示用户的密码字段必须是 BCrypt(cost=10) 哈希，
  且用一个【明显是演示值】的口令（如 "VerbotDemo2026!"）对应的哈希，
  并在注释里写明"演示账号，正式环境必须修改"。
- 不得为了让演示"更省事"而放宽沙箱白名单或跳过校验

【已知陷阱】
1. 演示 Agent 的 workspace_path 要指向一个【真实存在】的目录，
   否则 file_search 会因为 must_exist 校验失败。
   建议用当前用户的 Desktop。但 seed.sql 是入库脚本，
   【不能硬编码某个人的绝对路径】——不同成员的桌面路径不同
   （C:\Users\Lenovo\Desktop vs C:\Users\其他人\Desktop）。
   解决方案二选一，自行判断并在报告里说明：
   (a) seed.sql 里写一个占位值（如 'C:/Users/Public/VerbotDemo'），
       并额外提供一个 scripts/setup-demo.ps1 让每个成员在本机把它
       UPDATE 成自己的桌面路径；
   (b) seed.sql 里用一个仓库内的演示目录（如 仓库根/demo-workspace/），
       并在该目录放几个示例 PDF/TXT 文件，这样四人环境完全一致、可复现。
   【推荐 (b)】——它让演示数据可复现、可进版本库、不依赖个人机器路径，
   而且 P1 的安全用例（S1-S6）也需要真实测试文件。
   若选 (b)，需要新建 demo-workspace/ 目录并放 3-5 个小样本文件
   （含至少一个 .pdf、一个 .txt、一个 .docx、一个 .xlsx，供 file_read 的四种格式测试），
   样本内容用无害的占位文本即可，【不要】放任何真实个人文件。
   同时该目录【不要】加进 .gitignore（它是要入库的演示数据）。
2. 演示 Agent 需要绑定 skills。agent_skills 是关联表，
   要给演示 Agent 绑定 P1 可用的 6 个技能（不绑 code_exec / shell_exec）。
   注意外键与唯一约束，重复执行 seed.sql 不能报错（保持幂等，
   参照 skills 段落用的 ON DUPLICATE KEY UPDATE 或 INSERT IGNORE 写法）。
3. 演示 Agent 可能需要一个 api_key 记录（agent_configs.api_key_id 外键）。
   若要插入，encrypted_key 字段【不能填明文也不能填假密文】——
   填一个明确标注为"演示占位，需用 Java 的 AES 加密后替换"的值，
   并在注释里说明如何用 CryptoConfig 生成真实密文。
   或者让 api_key_id 为 NULL（若 schema 允许），由成员自行在前端创建真实 Key。
   【以 schema.sql 的实际约束为准】，先读它再决定。
4. Redis 键的字段名必须与 contracts/ws/events.md §5.1/§5.2 一一对应
   （P1落地设计 §6.2 已列出）：
   - agent:status:{user_id}:{agent_id}  → Hash：status / task_id / message /
     agent_name / updated_at
   - task:progress:{user_id}:{task_id}  → Hash：progress / step_order / total_steps /
     step_description / tool_used
   - agent:heartbeat:{agent_id}         → String，TTL 30 秒
   - session:global:{user_id}           → **List**，P1 不启用
   verify-redis.ps1 要能校验这些键的【类型】与【字段名】是否符合规范。
   注意：P1 阶段这些键由 Python 侧（T6/T7，Wave 2）写入，
   所以本任务的脚本要支持"键不存在时给出清晰提示"而不是报错退出——
   Wave 1 结束时它们本来就该是空的。
5. .env.example 要新增的 5 个变量（P1落地设计 §十）：
   JWT_SECRET、WEB_SCRAPE_ALLOWED_DOMAINS、TOOL_RATE_LIMIT_PER_MIN、VOICE_UPLOAD_MAX_MB、
   **ASR_LOCAL_BASE_URL（D40）**。
   `ASR_LOCAL_BASE_URL` 的注释要写明「**本地语音通道（SenseVoice-Small 独立服务）地址，
   由 G0-7 实测端口后填写，形如 `http://127.0.0.1:<port>`；留空 = 本地通道未配置**」，
   并**核对它与 G0-7 报告里的端口一致**、且不与 6379/8001/3306/8000/8080/5173 冲突。
   （G0-7 的服务在本仓库之外，只校验配置值，不校验进程是否存在。）
   但 T0 实际新增的配置项可能更多（还有 jwt_algorithms、file_read_max_mb、
   file_read_max_chars、file_type_blocklist、sandbox_temp_dirname、
   web_scrape_allowed_ports、web_scrape_max_response_mb、web_scrape_timeout_*、
   voice_upload_max_seconds）。【以 T0 报告与实际 config.py 为准】，
   逐个核对补全，不要只补 P1落地设计 里列的这几项。
   JWT_SECRET 的注释必须写明【从系统环境变量注入，不要填在此文件里】。
   WEB_SCRAPE_ALLOWED_DOMAINS 要给出示例格式（逗号分隔的域名，不含协议前缀），
   并注明"留空表示拒绝全部出站抓取"（这是 T0 里定义的语义）。
6. .env.example 里已有的条目【一个都不要改】，只新增。
   特别是 DASHSCOPE_API_KEY、INTERNAL_KEY 这些密钥项的既有说明不要动。
7. 自检脚本要能在【服务未启动】时给出清晰的分项结论，而不是抛异常。
   参照 dev.ps1 的 Test-Port 写法（它已经处理好了连接失败的情况）。

【动作】
第一部分：演示数据
1. 读 schema.sql 的 users / agent_configs / api_keys / agent_skills / user_settings 表定义，
   确认必填字段、外键、唯一约束、默认值。
2. 读 seed.sql 现状（G0-2 已改过），确认 skills 段落的 8 条记录与写法风格。
3. 按【已知陷阱】第 1 条决定 workspace_path 方案（推荐方案 b：仓库内 demo-workspace/）。
   若选 b，创建该目录并放入样本文件：
   - sample-report.pdf（可以是极小的合法 PDF，内容为一行占位文字）
   - sample-notes.txt、sample-doc.docx、sample-data.xlsx
   - 一个用于测试类型黑名单的 dummy.txt（不要放真的 .exe，
     类型黑名单用单测覆盖即可，仓库里不该有可执行体）
   在目录里放一个 README.md 说明这些文件的用途（P1 演示与测试固件）。
4. 在 seed.sql 新增演示数据段落（放在 skills 段落之后，保持文件结构清晰）：
   - 1 个演示用户（用户名如 demo，密码为 BCrypt 哈希，
     phone/email 按 schema 约束填写，注意 email 可空但唯一索引允许多个 NULL）
   - 1 个演示 Agent（name="百炼助手"，role_description 与 system_prompt 写清楚它是
     P1 演示用的文件助手，workspace_path 按第 3 步的方案，max_turns、temperature 用默认）
   - agent_skills 绑定 6 个 P1 可用技能
   - 按 schema 约束决定是否需要 api_keys 记录（见【已知陷阱】第 3 条）
   - user_settings 记录（播报开关、音量、主题等，按 schema 字段给合理默认值）
   每段都加注释说明用途与依据（纠正项 C2、D36、P1落地设计 §4.8）。
5. 保证幂等：连续执行两次 seed.sql 不报错、结果一致
   （用 INSERT ... ON DUPLICATE KEY UPDATE 或先 DELETE 再 INSERT，
   参照 skills 段落的既有写法）。
6. down -v 重建数据库并验证：
   - SELECT 演示用户、演示 Agent、绑定关系、user_settings 均正确
   - 演示 Agent 的 workspace_path 是一个真实存在的目录
   - 用 Python 侧的 resolve_safe_path 思路手工验证该路径能通过白名单
     （可以写一个一次性的验证脚本放临时目录，不进仓库）

第二部分：Redis 键校验脚本
7. 新建 scripts/verify-redis.ps1：
   - 检查 6379 端口可达（参照 dev.ps1 的 Test-Port）
   - 用 docker exec verbot-redis redis-cli 执行校验（避免要求本机装 redis-cli）
   - 对四个键模式分别 SCAN，若存在则校验 TYPE 是否为预期
     （agent:status:* → hash、task:progress:* → hash、
      agent:heartbeat:* → string、session:global:* → **list**）
   - 对 hash 类型的键，用 HKEYS 校验字段名是否为 P1落地设计 §6.2 列出的集合
   - 校验 agent:heartbeat:* 的 TTL 是否 <= 30 秒
   - 键不存在时输出"（尚无数据，Wave 2 的 T6/T7 会写入）"而不是报错
   - 输出通过/失败汇总，退出码反映结果
8. 用 redis-cli 手工造几条符合规范的测试键，验证脚本能正确识别；
   再造几条【不符合】规范的（如 session:global 设成 hash、字段名写错、TTL 设成 60），
   验证脚本能报错。测完清理掉这些手工键。

第三部分：环境自检与 .env.example
9. 逐个核对 T0 实际新增的 config.py 字段，把 .env.example 补全
   （见【已知陷阱】第 5 条）。只新增，不改既有条目。
10. 新建 scripts/verify-p1-env.ps1，一键自检 P1 开工所需的全部环境项：
    - Docker 守护进程可用；MySQL(3306)、Redis(6379)、RedisInsight(8001) 端口监听
    - verbot 库存在且为 17 张表（可复用 verify-db.ps1）
    - skills 表为 8 条且 phase 正确
    - 演示用户与演示 Agent 存在，workspace_path 目录真实存在
    - Redis 键规范校验（调用 verify-redis.ps1）
    - conda 环境 verbot 存在，关键包可导入
    - 必需的环境变量已设置且非空：DASHSCOPE_API_KEY、INTERNAL_KEY、JWT_SECRET
      【只检查是否存在，绝不打印值】
    - .env 文件存在（若在 ai-python/ 下）且未被 git 跟踪
    - output/ 目录存在
    - 三个服务的端口状态：8080(Java)、8000(Python)、5173(前端)——
      未启动时给提示而非报错（Wave 1 阶段它们可能还没起）
    - 输出一个清晰的分项汇总表与总体结论，退出码反映结果
11. 实际运行 verify-p1-env.ps1，把输出记进报告。
12. 确认 .gitignore 不需要为 demo-workspace/ 添加例外（它应该被跟踪）。
    若发现被忽略，【上报】而不是自己改 .gitignore（该文件在本任务可写范围内
    但改它会影响全仓库，谨慎起见先上报）。
13. 撰写执行报告。

【验收标准】
- [ ] seed.sql 新增了演示用户、演示 Agent、agent_skills 绑定（6 个 P1 技能）、
      user_settings，且【未改动】G0-2 冻结的 skills 段落（附 git diff）
- [ ] seed.sql 连续执行两次不报错、结果一致（幂等，附两次执行输出）
- [ ] 演示用户的密码字段是 BCrypt 哈希，【seed.sql 中无任何明文口令与真实密钥】
- [ ] 演示 Agent 的 workspace_path 指向【真实存在】的目录，
      且该方案不依赖某台机器的个人路径（或已提供 setup 脚本并说明）
- [ ] 演示 Agent 只绑定了 6 个 P1 可用技能，【未绑定】code_exec / shell_exec
- [ ] 若采用了 demo-workspace/ 方案：目录已建、含 4 种格式的样本文件、
      有 README 说明、且未被 .gitignore 忽略（附 git status 证明已跟踪）
- [ ] scripts/verify-redis.ps1 可独立运行，能校验四个键的类型、字段名与 TTL，
      且 session:global 的类型校验为 **list**
- [ ] verify-redis.ps1 对"键不存在"给出清晰提示而非报错；
      已用手工造的合规/不合规键验证过它的判别能力（附两次输出）
- [ ] .env.example 已补全 T0 新增的【全部】配置项（不止 4 个），
      既有条目【一个都没改】（附 git diff）
- [ ] .env.example 中 JWT_SECRET 明确标注"从系统环境变量注入，不要填在此文件"，
      且【无任何真实值】
- [ ] scripts/verify-p1-env.ps1 可独立运行，输出分项汇总与总体结论，
      已实际运行并附输出
- [ ] verify-p1-env.ps1 检查环境变量时【只判断存在性，不打印值】（附脚本相关片段）
- [ ] schema.sql、app/**、environment.yml、docker-compose.yml、dev.ps1、
      contracts/**、backend-java/**、frontend/** 均未被修改（附 git status）
- [ ] 数据库重建后 17 张表、8 条 skills、演示数据全部正确（附查询输出）

【上报条件】
- schema.sql 的 agent_configs 表缺少 workspace_path 字段，或其约束导致无法插入演示数据
- api_keys 表的 encrypted_key 为 NOT NULL 且无法用占位值满足
  （需要真实的 AES 密文，而生成它要依赖 Java 侧的 CryptoConfig）
- agent_skills 表的外键或唯一约束导致幂等插入无法实现
- users 表的 phone 唯一约束导致演示用户重复插入失败
- demo-workspace/ 目录被 .gitignore 的某条规则意外忽略
- T0 报告缺失，无法确定 config.py 实际新增了哪些字段
- Redis 容器名与 docker-compose.yml 中的 container_name 不一致（脚本会失效）
- 需要修改 schema.sql 才能插入演示数据

【执行报告格式】
# T5 执行报告
## 一、结论
## 二、workspace_path 方案的选择与理由（含四人环境一致性说明）
## 三、演示数据清单（用户 / Agent / 技能绑定 / 设置，附实际查询输出）
## 四、demo-workspace 样本文件清单（若采用该方案）
## 五、幂等性验证（两次执行的输出对比）
## 六、verify-redis.ps1 的实现与判别能力验证（合规/不合规键的各一次输出）
## 七、.env.example 新增条目清单（逐项列出，与 T0 的 config.py 字段对照）
## 八、verify-p1-env.ps1 的检查项清单与实际运行输出
## 九、安全自查（无明文口令、无真实密钥、环境变量只判存在性）
## 十、遗留问题与需人确认事项
````

---

## 附录 A：Wave 1 出口门禁

T0-T5 全部完成后逐条核对（共 **26 项**）。**全绿才派发 Wave 2（T6-T9）**。

| # | 出口条件 | 来源 |
|---|---|---|
| 1 | `config.py` 已扩展且既有字段未变；`asr_fallback_enabled` 默认已改为 `False`；**【D40】`asr_local_base_url` 已新增且默认 `""`，`asr_provider` 取值未被改名** | T0 |
| 2 | 6 个工具全部可执行，与 `seed.sql` 的 8 条 `skills` 逐项一致 | T1 |
| 3 | `P1落地设计` §1.2 的 **S1-S10** 安全用例全部有单测且通过 | T1 |
| 4 | `ErrorCode` 类未被修改；4 个新异常类复用冻结码值 | T1 |
| 5 | `net_guard.py` 的出站校验覆盖内网/环回/链路本地/元数据/非法端口/重定向逐跳 | T1 |
| 6 | ASR 手动模式（`enable_turn_detection=False` + `commit()`）实现并验证 | T2 |
| 7 | TTS 返回真实音频，代码中无任何静音/占位音频生成逻辑 | T2 |
| 8 | `voice.py` 鉴权已改为**真实校验签名**的 JWT，未复用 `ws.py` 的旧逻辑 | T2 |
| 9 | 模型名/音色/接入地址与 G0-5 实测结论完全一致（三方对照表已给出） | T2 |
| 10 | **【D40】本地通道按独立服务实现**：`httpx` 打 `{asr_local_base_url}/v1/audio/transcriptions`，返回 `provider="sensevoice_local"`；未配置/服务不可用时给**明确报错**而非空文本；仓库内**无** faster-whisper / funasr / torch 的导入；**双通道对照表**已给出 | T2 |
| 11 | `classify()` 已实现，签名与 `IntentResult` 字段未变 | T3 |
| 12 | 意图标签集为固定常量；`suggested_skills` 经双重过滤 | T3 |
| 13 | JSON 解析失败有兜底（重试 1 次 → 降级纯问答，不抛异常、不伪造置信度） | T3 |
| 14 | `agent` + `task` 模块覆盖 `java-api.yaml` 全部对应路径 | T4 |
| 15 | `GET /api/v1/agents/status` 直连 Redis，未调 Python、未查 `agent_configs.status` | T4 |
| 16 | 调 Python 的请求体含 `user_id` 与解密后的 `api_key`，且明文不落日志不回前端 | T4 |
| 17 | 无 WebSocket 端点、无 `agent_states` 表/Entity、无回显验证码的调试接口 | T4 |
| 18 | QQ 邮箱 SMTP 通道可用，`verification_codes` 落库为 SHA-256 摘要 | T4 |
| 19 | 演示 Agent 的 `workspace_path` 指向真实目录，且方案不依赖个人机器路径 | T5 |
| 20 | `verify-redis.ps1` 与 `verify-p1-env.ps1` 可独立运行并已实际跑通 | T5 |
| 21 | `.env.example` 已补全 T0 的全部新配置项（**含 `ASR_LOCAL_BASE_URL`**），既有条目未改，无真实密钥 | T5 |
| 22 | `pytest` 全部通过（原 39 + T0/T1/T2/T3 新增），无回归 | T0-T3 |
| 23 | `mvn compile` 与 `mvn test` 通过，`mvn spring-boot:run` 可启动 | T4 |
| 24 | 各卡的 `git status` 证明未越界修改他人所有权范围的文件 | 全部 |
| 25 | 六份执行报告齐备，且"给下游任务的移交说明"章节均已填写 | 全部 |
| 26 | **【D40】`.env` / `.env.example` 里的 `ASR_LOCAL_BASE_URL` 与 G0-7 实测端口一致，且该端口不与 6379/8001/3306/8000/8080/5173 冲突** | T0 + T5 |

## 附录 B：Wave 1 文件所有权与冲突检查

| 智能体 | 独占写权限 | 与其他卡的边界 |
|---|---|---|
| `AG-PY-CORE`（T0，串行） | `app/core/config.py`、`.env.example`、`tests/test_config.py` | **必须先完成并合并**，T1/T2/T3 都依赖新配置项 |
| `AG-PY-TOOL`（T1） | `app/tools/**`、`app/safety/**`、`app/schemas/common.py`（仅新增 4 个异常类）、5 个测试文件 | 不得改 `app/core/**`（T0/T3）；不得改 `schemas/internal.py`（T6） |
| `AG-PY-VOICE`（T2） | `app/services/asr.py`、`tts.py`、`app/routers/voice.py`、2 个测试文件 | 不得改 `schemas/voice.py`、`config.py`、`llm.py`、`ws.py`；**【D40】本地通道依赖 G0-7 已部署的独立服务，以及 `.env` 中回填的 `ASR_LOCAL_BASE_URL`——G0-7 未完成则本卡不得开工** |
| `AG-PY-CORE`（T3） | `app/core/intent.py`、`app/core/prompts/`、`tests/test_intent.py` | 不得改 `llm.py`、`orchestrator.py`、`memory.py`、`state.py`、`schemas/internal.py` |
| `AG-JAVA`（T4） | `backend-java/.../agent/**`、`task/**`、`auth/service/`（仅新增发信类）、`application*.yml`（仅新增）、`resources/mapper/`、Java 测试 | 不得改 `common/**`、`auth/` 既有文件、`callback/**`、`pom.xml` |
| `AG-INFRA`（T5） | `database/seed.sql`（仅新增演示数据段）、`scripts/verify-redis.ps1`、`scripts/verify-p1-env.ps1`、`.env.example` | 不得改 `schema.sql`、`skills` 段落、`app/**`、`environment.yml`、`dev.ps1` |

**两处需要注意的重叠**：

1. **`.env.example`**：T0 与 T5 都列了它。按上表，**T0 先做**（它知道自己新增了哪些字段），
   T5 只做**核对与补漏**，且必须在 T0 合并之后执行。若两者被同时派发，T5 会覆盖 T0 的改动。
2. **`AG-PY-CORE` 同时承担 T0 与 T3**：这两张卡是同一个智能体角色，
   **必须串行**（T0 → T3），不能并行。这也意味着 A 在 Wave 1 的实际并发上限是
   4 个智能体（PY-TOOL / PY-VOICE / PY-CORE / JAVA / INFRA 中，PY-CORE 串行执行两张卡）。
3. **【D40】T2 多了一个 Gate 0 前置**：本地通道要调 **G0-7 部署的独立服务**，
   服务地址经 **T0 的 `asr_local_base_url`** 落到 `.env`。
   因此存在一条跨卡链：**G0-7 实测端口 → T0 新增字段并回填 `.env.example` → T2 实现调用**。
   T2 若发现 `asr_local_base_url` 仍为空，应**停止并上报**，不要自己起服务或猜端口。
   另外 G0-7 的**服务本身不在本仓库**（独立环境/独立进程），
   所以它**不进**本附录的文件所有权表，也不受 Wave 1 的 `git status` 校验约束。

**推荐派发顺序**：

```
第 1 步（串行）  T0  ────────────────────────────┐
                                                ↓
第 2 步（并行）  T1(AG-PY-TOOL)  T2(AG-PY-VOICE)  T3(AG-PY-CORE)  T4(AG-JAVA)  T5(AG-INFRA)
                     └─ T5 需在 T0 之后；T3 需在 T0 之后；T1/T2 需在 T0 之后
                     └─ T4 只依赖 Gate 0，可与 T0 并行启动（不依赖 config.py）
```

即：**T4 可以与 T0 同时开始**（Java 侧不碰 Python 配置），其余四张卡等 T0 合并后并行。

## 附录 C：Wave 1 完成后的下一步

Wave 1 出口全绿后，派发 Wave 2（见 `doc/多Agent执行计划.md` §3.2）：

| 卡 | 角色 | 内容 | 依赖 |
|---|---|---|---|
| T6 | `AG-PY-CORE` | LangGraph 单 Agent 图 + 状态机写 Redis | T1 + T2 + T3 + T4 |
| T7 | `AG-PY-STATE` | 回调落库重试 + **WS 的 JWT 签名校验补全** | T4 + G0-3；需接手 T2 移交的 JWT 依赖 |
| T8 | `AG-WEB` | `Voice.vue` 桌面语音助手调试页 | T2 + G0-3 |
| T9 | `AG-JAVA` | `callback` 模块六个入口完整落库 | T4 |

> **T7 有一个安全缺口必须补**：`routers/ws.py` 第 31 行的 `TODO(P1)` 指出当前
> **只校验 JWT 的三段结构与 `exp`、未验签名**——不补则任何人可伪造 token
> 订阅他人 Agent 状态。T2 已经为 voice 接口新建了真实校验签名的依赖，
> T7 要把 ws.py 也切过去。这一项在《安全沙箱设计》§九 的检查清单里是第 13 项。

Wave 2 的提示词尚未编写。需要时按本文同样的七段式格式补写。

---

*Verbot 项目组 · 2026-10-01 · 本文档为 L2，随 Wave 1 执行结果更新*

