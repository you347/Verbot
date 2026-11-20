# SE-1 · 修复：API Key「解密失败」可诊断性 + 稳定密钥供给 + 启动告警（Wave1 · 实现·运维向）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P1 / §3 全局硬约束 / §6 停手；`doc/安全沙箱设计.md` §五（API Key 策略）；`database/schema.sql:104-119`（api_keys.encrypted_key AES-256-GCM）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/se/report/SE-1-报告.md`（新建）
- 本卡是**运维修复 + 可诊断性增强**，不是「改加密算法」。根因已取证（§0），禁止推翻。

---

## 0. 前置事实（先读，读错白干一轮）

1. **根因 = 密钥不一致，非算法 bug**。`scripts/verify-runtime.ps1:94-97`：当机器无 `$env:API_KEY_SECRET` 时，注入**进程内随机 256-bit Base64 密钥**（`RandomNumberGenerator` 每次重启都不同），:103 打印「value never printed」，:1156 跑完 `$env:API_KEY_SECRET=$null` 清空。
   - 加密发生在 `ApiKeyServiceImpl.create():84` `aesUtils.encrypt(plainKey)`（用**当时**的密钥）。
   - 解密发生在 `AgentServiceImpl.start():463` `aesUtils.decrypt(apiKey.getEncryptedKey())`（用**重启后**的密钥）。
   - 两次密钥不同 → GCM 认证标签校验失败 → `AesUtils.decrypt():139-141` catch `GeneralSecurityException` → `decryptFailed():152-153` 抛 `BusinessException(INTERNAL_ERROR=50001,"API Key 解密失败")`。
2. **错误收敛是有意安全设计**。`AesUtils.decrypt:140` 注释「认证标签校验失败、密钥不匹配等统一收敛，不泄漏失败细节」。**不得**为了诊断把「密钥不匹配 vs 密文损坏」区分回显给客户端（侧信道）。诊断只能落**服务端日志**且**不含密钥/明文**。
3. **未配置是另一条路径**。`requireConfigured():145-149` 当 `secretKey==null` 抛「API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）」——与「解密失败」是**不同消息**。`CryptoConfig:46-51` 允许空密钥**静默启动**（:26-27 注释「以免因本地未注入密钥而阻断服务启动」），不 fail-fast。
4. **密钥解析**：`parseKey():159-179` 接受 64 位 hex 或 Base64(32 字节)；空白→null（未配置）；格式非法→`IllegalStateException`。
5. **既有 E2E 夹具教训**（主控 G-6 曾跑）：一次性密钥 + 临时绑定 agent1 + 进程内注入密钥跑真后端 E2E，跑完清理。说明**进程内随机密钥只适合一次性 E2E**，不适合持久 api_keys 行。
6. **密钥铁律**：`API_KEY_SECRET`/`VERBOT_API_KEY_AES_KEY`/`DASHSCOPE_API_KEY`/`JWT_SECRET` 真实值在 Windows 用户环境变量。**只判断有没有，禁止读取/回显值**；不得写进 `.run/`、报告、卡面、commit、源码、yml、日志。
7. **服务**：8082 Java。**禁止重启/kill 服务、禁止起真壳**。改 Java 后 live :8082 不热更，验收以 `mvn -q test`（Mockito 单测）+ 源码自查为准；真壳/真后端 E2E 由主控在门禁跑（需用户授权重启）。
8. 开工前现采 `git status --short` 作快照；定位**按符号名**不按行号。

## 1. 可写路径（白名单，除此之外一行不动）

- `backend-java/src/main/java/com/verbot/common/util/AesUtils.java`（仅：增**不可逆密钥指纹**日志 + decryptFailed 服务端 WARN；不改加解密算法/收敛语义/对外消息）
- `backend-java/src/main/java/com/verbot/common/config/CryptoConfig.java`（仅：启动期未配置/指纹 WARN 日志；不改 Bean 装配逻辑与 @Value 来源）
- `backend-java/src/main/java/com/verbot/agent/service/AgentServiceImpl.java`（仅：`start()` 解密失败处补**服务端**诊断日志，含 agentId/keyId 上下文，不含密钥/明文；不改下发契约）
- `backend-java/src/test/java/com/verbot/common/util/AesUtilsTest.java`（新建或扩：指纹/诊断单测，**不打印密钥**）
- `scripts/verify-runtime.ps1`（仅：密钥供给段——优先用既有 env / 持久密钥，随机兜底加**响亮告警**；不改其余验证逻辑）
- `scripts/provision-api-key-secret.ps1`（**新建**：一次性生成稳定密钥并持久化到 **gitignored 本地文件** 或指导设用户 env；**不硬编码密钥、不 echo 值到报告**）
- `.gitignore`（仅：追加持久密钥文件路径，如 `scripts/.api-key-secret.local`）
- `doc/电子规划/se/report/SE-1-报告.md`（新建）

## 2. 禁止

- 改 AES-256-GCM 算法、IV/Tag 长度、`parseKey` 取值规则、对外错误消息文本（「API Key 解密失败」/「未配置」保持，避免契约/前端文案漂移）。
- 把「密钥不匹配 vs 密文损坏」区分**回显客户端**（侧信道）；诊断只落服务端日志。
- **读取/回显/日志/报告/commit 任何密钥明文或可逆材料**；指纹必须是**不可逆**（SHA-256 截断），不得用 Base64/hex 原样。
- 硬编码密钥进源码/yml/脚本；把密钥写进 `.run/` 或报告。
- 自行设持久 Windows 用户 env 密钥 / 改密钥供给**策略**（这是**用户裁决**，见 §5 上报）；本卡只**提供**稳定供给路径与告警，不替用户决定写死。
- 重启/kill 服务、起真壳、改端口；commit/push/stash/checkout/reset/clean；stage `ai-python/.env` 或任何密钥文件。
- 碰白名单外（尤其 `ApiKeyServiceImpl` 加密逻辑、python-internal 下发契约、前端）；修 `test_wake.py` flake；引用 L3 编码。

## 3. 动作

### 动作 1 · 不可逆密钥指纹（AesUtils）
- 增私有方法 `keyFingerprint()`：对 `secretKey.getEncoded()` 做 `SHA-256`，取**前 8 hex**返回（如 `a1b2c3d4`）。`secretKey==null` → 返回 `"unconfigured"`。**绝不返回/日志原密钥**。
- 构造期或首次使用时计算一次缓存（指纹不可逆，可安全日志）。
- `decryptFailed()` 改为：先 `log.warn("API Key 解密失败 keyFp={} cipherFp={}（可能因加密密钥与当前 API_KEY_SECRET 不一致，如重启后密钥变化；请用 provision-api-key-secret.ps1 固定密钥后重建 api_keys）", keyFingerprint(), cipherFingerprint(cipherTextBase64))`，再抛**原文** `BusinessException(INTERNAL_ERROR,"API Key 解密失败")`。
  - `cipherFingerprint` = 对密文 Base64 字符串 SHA-256 前 8 hex（密文本身非秘密，但只取指纹便于关联，不日志全文）。
  - **对外异常消息逐字不变**；诊断只在服务端 WARN。
- 用 SLF4J（项目既有日志门面），不引入新依赖。

### 动作 2 · 启动期告警（CryptoConfig）
- `aesUtils` Bean 创建后：
  - `keyMaterial` 空白 → `log.warn("API_KEY_SECRET / VERBOT_API_KEY_AES_KEY 均未配置：API Key 加解密不可用，发起对话将报『未配置』。请运行 scripts/provision-api-key-secret.ps1 或设用户环境变量。")`（**不阻断启动**，保持 :26-27 既有语义）。
  - 已配置 → `log.info("API Key 加密密钥已配置 keyFp={}", aesUtils.keyFingerprint())`（指纹不可逆，便于跨重启比对是否同一密钥）。
- 不改 @Value 来源与 Bean 装配。

### 动作 3 · start() 诊断上下文（AgentServiceImpl）
- `start():463` 解密处包 try/catch（或在不改下发逻辑前提下）：捕获 `BusinessException` 时 `log.warn("Agent 启动解密 API Key 失败 agentId={} keyId={} keyFp={}（对外消息不变）", agentId, apiKey.getId(), ...)` 后**原样重抛**（不改对外行为/错误码）。
- **不改** `pythonInternalClient.startAgent(...)` 下发契约与 `AgentStartPayload`。

### 动作 4 · 稳定密钥供给（scripts）
- **新建 `scripts/provision-api-key-secret.ps1`**：
  - 若 `$env:API_KEY_SECRET` 已存在 → 打印「已配置（值不显示），keyFp 可由 Java 启动日志查看」，**不覆盖**。
  - 否则生成一次性 32 字节 Base64 密钥，写入 **gitignored** `scripts/.api-key-secret.local`（权限收紧），并打印**指导**：「已生成稳定密钥到 scripts/.api-key-secret.local（已 gitignore）。请将其设为用户环境变量 API_KEY_SECRET（[Environment]::SetEnvironmentVariable('API_KEY_SECRET', (Get-Content ...), 'User')），或让 verify-runtime 读取它。**值不在此显示**。」
  - **绝不 echo 密钥值到 stdout/报告**；只写文件 + 指导。
- **改 `verify-runtime.ps1:94-97` 密钥供给段**：优先级 = 既有 `$env:API_KEY_SECRET` > 持久文件 `scripts/.api-key-secret.local`（若存在则读入 `$env:API_KEY_SECRET`）> 随机兜底。随机兜底时**响亮告警**：「[WARN] 使用进程内随机密钥，仅适合一次性 E2E；持久 api_keys 行重启后将解密失败。请运行 provision-api-key-secret.ps1 固定密钥。」:1156 清空逻辑保留（随机兜底才清；持久/env 不清）。
- `.gitignore` 追加 `scripts/.api-key-secret.local`（确认不被 stage）。

### 动作 5 · 单测（AesUtilsTest）
- 指纹不可逆：`keyFingerprint()` 输出 8 hex 且**不等于**密钥 hex/Base64 任何子串；null 密钥→`"unconfigured"`。
- 同密钥 encrypt→decrypt 往返成功；**不同密钥** decrypt→抛 `BusinessException` 消息**逐字**「API Key 解密失败」（断言对外消息不变）。
- 未配置→「API Key 加密密钥未配置…」（原文）。
- **测试日志/断言不得打印密钥明文**；用固定测试密钥（非真实 env 值）且测试密钥**不写进报告**（报告只贴「通过/失败 + 计数」，不贴密钥）。
- 贴 `mvn -q test` 原始输出（含既有用例仍绿）。

## 4. 验收（每条贴原始输出，不许只写「通过」）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 根因复现 | 单测：密钥 A encrypt → 密钥 B decrypt → 抛「API Key 解密失败」；贴断言原文（**不贴密钥值**） |
| V-2 | 指纹不可逆 | `keyFingerprint()` 8 hex，不含密钥材料；null→unconfigured；贴单测输出 |
| V-3 | 对外消息不变 | decryptFailed/requireConfigured 对外异常文本逐字未改；贴 diff 关键行 |
| V-4 | 服务端诊断 | decryptFailed WARN 含 keyFp/cipherFp +  remediation 指引；start() WARN 含 agentId/keyId；贴日志格式原文（**用测试密钥，不含真实值**） |
| V-5 | 启动告警 | CryptoConfig 未配置 WARN / 已配置 keyFp INFO；不阻断启动；贴代码 + 单测/源码自查 |
| V-6 | 稳定供给 | provision 脚本生成 gitignored 文件、不 echo 值；verify-runtime 优先 env>持久>随机+告警；贴脚本关键段 + `.gitignore` diff |
| V-7 | 不泄密 | 全卡 diff/报告/日志**无密钥明文/可逆材料**；`git status` 不含 `.api-key-secret.local`（已 ignore）；贴自查结论 |
| V-8 | 单测全绿 | `mvn -q test` 原始输出（既有 + 新增），失败=0 |
| V-9 | 工作区自查 | 相对开工快照只多白名单文件；不提交不 push |

## 5. 上报主控 / 用户（停手条件）

- **密钥策略需用户裁决**（不自行写死）：是否设**持久 Windows 用户 env `API_KEY_SECRET`**（推荐，跨重启稳定）vs 依赖 gitignored 本地文件。本卡提供两条路径 + 告警，**最终采用哪条由用户定**。报告列出选项与利弊，不替用户决定。
- 若实测发现**已有 api_keys 行**是用旧随机密钥加密的（重启后必失败）→ 上报：需用户在固定密钥后**重建受影响 api_keys 行**（重新录入 Key），本卡不自行删/改库行。
- 若需改对外错误消息 / 加密算法 / 下发契约 / 碰 ApiKeyServiceImpl 加密逻辑 → 停（越白名单/改契约）。
- 若需重启 Java 跑真后端 E2E 验证 → 停，交主控（需用户授权重启）；本卡验收以单测 + 源码自查为准。
- 发现根因被推翻（如 decrypt 失败另有原因）→ 贴证据交主控，不蒙混。