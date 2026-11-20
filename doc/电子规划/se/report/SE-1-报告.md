# SE-1 执行报告 · API Key「解密失败」可诊断性 + 稳定密钥供给 + 启动告警

- 卡：`doc/电子规划/se/cards/SE-1-APIKEY.md`（Wave1 · Lane SE-1 · 实现·运维向）
- 仓库：`C:\Users\Lenovo\Desktop\Verbot`（branch `master`）
- 开工 HEAD：`7d07897`（2026-11-20 19:34:42 +0800）
- 开工快照（`git status --short`）：仅 `?? doc/电子规划/se/`（规划文档未跟踪）
- 结论：**根因未推翻**（密钥不一致，非算法 bug）；三件事已落地；V-1~V-9 全绿；需用户裁决密钥策略 + 既有 api_keys 行处置（见 §5）。
- 未提交（无 commit/push/stash），未重启/kill 任何服务，未起真壳，未写库。

---

## 1. 取证原文（改动前基线，按符号名定位）

### 1.1 随机密钥注入（根因入口）

`scripts/verify-runtime.ps1`（改动前 :89-103）：

```powershell
# Java encrypts/decrypts api_keys with API_KEY_SECRET. When the machine has none,
# inject a process-local random 256-bit secret so the e2e key we create through the
# public API can be encrypted and read back by the Java process this script starts.
$script:ApiKeySecretInjected = $false
if (-not $env:API_KEY_SECRET) {
    $secretBytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($secretBytes)
    $env:API_KEY_SECRET = [Convert]::ToBase64String($secretBytes)
    $script:ApiKeySecretInjected = $true
}
...
if ($script:ApiKeySecretInjected) {
    Write-Host '[NOTE] API_KEY_SECRET was missing: a process-local random secret was injected for this run (value never printed).' -ForegroundColor DarkYellow
}
```

脚本收尾（改动前 :1156，改动后 :1179）：`if ($script:ApiKeySecretInjected) { $env:API_KEY_SECRET = $null }`
—— 每次运行随机生成、跑完清空；持久 `api_keys` 行在下次重启后必然换钥。

### 1.2 加密与解密两侧

- 加密：`ApiKeyServiceImpl.create()` → `entity.setEncryptedKey(aesUtils.encrypt(plainKey))`（:84）
- 解密：`AgentServiceImpl.start(long userId, long agentId)` → `String plainKey = aesUtils.decrypt(apiKey.getEncryptedKey())`（改动前 :463）
- `AesUtils.decrypt`（改动前 :133-143）：GCM `cipher.doFinal` 抛 `GeneralSecurityException` → `throw decryptFailed()`；注释「认证标签校验失败、密钥不匹配等统一收敛，不泄漏失败细节」
- `AesUtils.decryptFailed`（改动前 :152-154）：`new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 解密失败")`
- `AesUtils.requireConfigured`（改动前 :145-149）：`secretKey == null` → 「API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）」
- `CryptoConfig.aesUtils(...)`（改动前 :46-51）：`keyMaterial` 空白仍 `new AesUtils(keyMaterial)`，**允许空密钥静默启动**（原注释：以免因本地未注入密钥而阻断服务启动）

⇒ 加密时用运行期随机密钥、重启后解密用另一把（或未配置），GCM 认证失败，对外 50001「API Key 解密失败」。

### 1.3 现场环境

- 当前 shell 检测 `API_KEY_SECRET`：**不存在**（仅 `[ -n "${API_KEY_SECRET:-}" ]` 判断有无，未读取值）。
- MySQL 只读查询（`verbot-mysql`，未读密文）：

```text
docker ps --format '{{.Names}}' | grep -x 'verbot-mysql'
verbot-mysql

SELECT COUNT(*), COALESCE(MIN(created_at),'-'), COALESCE(MAX(created_at),'-') FROM api_keys;
2	2026-11-07 23:41:28	2026-11-15 15:16:35
```

⇒ 库中已有 **2 条** api_keys 行（创建于 11-07 / 11-15，早于本卡）。其加密密钥来源无法在不解密的前提下判定；若当时使用随机密钥，固定新密钥后这些行仍会 50001。本卡**未删/未改库行**，处置上报（§5）。

---

## 2. 改动清单（严格白名单）

| 文件 | 类型 | 改动摘要 |
|---|---|---|
| `backend-java/.../common/util/AesUtils.java` | M | +SLF4J；构造期计算 `keyFp`（SHA-256 前 8 hex，不可逆）；新增 `keyFingerprint()`（:101）；`decryptFailed(cipherTextBase64)` 落服务端 WARN（:181-186），对外消息**逐字不变**；新增 `cipherFingerprint`/`fingerprintOf`（:189-215）。算法/IV/Tag/parseKey/收敛语义未动 |
| `backend-java/.../common/config/CryptoConfig.java` | M | `aesUtils` Bean 创建后：未配置 → WARN（含处置指引）；已配置 → INFO `keyFp=`（:53-62）。不阻断启动，`@Value` 来源与装配逻辑未动 |
| `backend-java/.../agent/service/AgentServiceImpl.java` | M | `start()` 解密处 try/catch `BusinessException`：服务端 WARN 含 `agentId/keyId/keyFp`，**原样重抛**（:463-471）。下发契约未动 |
| `backend-java/src/test/java/com/verbot/common/util/AesUtilsTest.java` | N | 6 个单测：根因复现/指纹不可逆/往返/未配置消息/空密文消息/诊断 WARN 捕获（不打印密钥） |
| `scripts/verify-runtime.ps1` | M（仅密钥供给段 :90-127） | 供给优先级：env > `scripts/.api-key-secret.local` > 随机；随机兜底 3 行红色 WARN；env/file 不清空，随机仍按原逻辑清空（:1179） |
| `scripts/provision-api-key-secret.ps1` | N | 一次性生成 32 字节随机密钥 → Base64 → gitignored 本地文件；已有 env/文件 → SKIP 不覆盖；**绝不 echo 值**；打印设 env 的指导命令（值不出现在 stdout） |
| `.gitignore` | M | 追加 `scripts/.api-key-secret.local`（+2 行注释） |
| `doc/电子规划/se/report/SE-1-报告.md` | N | 本报告 |

**未碰**：`ApiKeyServiceImpl` 加密逻辑、`parseKey` 取值、python-internal 下发契约、前端、任何 `.vue`、`test_wake.py`、L3 归档。

> 注：卡动作 1 写「私有方法 keyFingerprint()」，但动作 2 要求 `CryptoConfig` 打印 `aesUtils.keyFingerprint()`——跨包调用必须 public。按动作 2 的可用性实现为 `public String keyFingerprint()`，不改变接口契约（内部工具类新增只读方法）。

---

## 3. 密钥策略选项与利弊（**上报用户裁决，本卡未替用户决定**）

| 方案 | 做法 | 优点 | 代价/风险 | 覆盖范围 |
|---|---|---|---|---|
| **A. 持久 Windows 用户环境变量 `API_KEY_SECRET`（推荐）** | 运行 `scripts/provision-api-key-secret.ps1` 生成稳定密钥，再执行脚本打印的 `[Environment]::SetEnvironmentVariable(...,'User')`（值不经过 stdout） | 跨重启稳定；OS 级；仓库零密钥；所有启动方式（`dev.ps1`/`stack.ps1`/`mvn spring-boot:run`/verify-runtime）一致 | 需用户设置一次并重启 Java 才生效；值存在用户注册表环境（本机可见） | **所有** Java 启动路径 |
| **B. gitignored 本地文件 `scripts/.api-key-secret.local`** | provision 生成；`verify-runtime.ps1` 自动读取 | 不用改用户 env；已 gitignore；文件权限收紧（icacls 仅当前用户） | 仅 `verify-runtime.ps1` 会读；`dev.ps1`/`stack.ps1`/直接 `mvn` 仍拿不到（需先导出 env）；文件丢失=密钥丢失 | verify-runtime 路径 |
| C. 进程内随机兜底（仅一次性 E2E） | 保持现状 | 零配置、用完即弃 | 重启必换钥；**持久 api_keys 行必然解不开**；本卡已加 3 行响亮 WARN | 仅一次性 E2E，不适用于持久行 |

本卡交付两条稳定路径 + 告警；验证时 provision 生成的文件已在证据采集后**删除**，避免替用户预选方案 B。请用户裁决采用 A / B（或 A+B）。

---

## 4. 验收原始输出（V-1 ~ V-9）

### V-1 根因复现（密钥 A encrypt → 密钥 B decrypt → 原文「API Key 解密失败」）

单测（`AesUtilsTest.java:116-127`）：

```java
String keyA = random_test_key();
String keyB = random_test_key();
String cipher = new AesUtils(keyA).encrypt("sk-test-root-cause-plaintext");
BusinessException ex = assertThrows(BusinessException.class,
        () -> new AesUtils(keyB).decrypt(cipher));
assertEquals("API Key 解密失败", ex.getMessage());
assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
```

Surefire 原始输出：

```text
-------------------------------------------------------------------------------
Test set: com.verbot.common.util.AesUtilsTest
-------------------------------------------------------------------------------
Tests run: 6, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.108 s -- in com.verbot.common.util.AesUtilsTest
```

用例名（surefire XML）：

```text
encrypt_with_a_decrypt_with_b_fails_with_frozen_message
key_fingerprint_is_irreversible
same_key_roundtrip_succeeds
decrypt_failure_warns_with_fingerprints_only
blank_ciphertext_keeps_frozen_message
unconfigured_keeps_frozen_message
```

> 测试密钥**运行时随机生成**（32 字节），不写入源码/报告/日志；上述断言不贴密钥值。

### V-2 指纹不可逆

单测（`AesUtilsTest.java:98-114`）断言：8 位小写 hex；等于独立复算的 SHA-256(密钥字节) 前 4 字节；不出现在 Base64/hex 密钥串中；不是密钥编码前缀；`null`/空白 → `unconfigured`。

```text
key_fingerprint_is_irreversible ... PASS（见 V-1 汇总：6/6，0 失败）
```

### V-3 对外消息逐字不变

HEAD 原文 vs 工作树，文本逐字一致（仅行号位置变化）：

```text
=== HEAD ===
148:                    "API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）");
153:        return new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 解密失败");

=== WORKTREE ===
170:                    "API Key 加密密钥未配置（请通过环境变量注入 256 位密钥）");
185:        return new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 解密失败");
```

diff 关键行（`decryptFailed` 仅新增 WARN 与参数，return 行原样保留）：

```diff
-    private BusinessException decryptFailed() {
+    private BusinessException decryptFailed(String cipherTextBase64) {
+        log.warn("API Key 解密失败 keyFp={} cipherFp={}（可能因加密密钥与当前 API_KEY_SECRET 不一致，"
+                        + "如重启后密钥变化；请用 provision-api-key-secret.ps1 固定密钥后重建 api_keys）",
+                keyFingerprint(), cipherFingerprint(cipherTextBase64));
         return new BusinessException(ResultCode.INTERNAL_ERROR, "API Key 解密失败");
     }
```

另：`AgentServiceImpl.start()` 只 `log.warn` 后 `throw e`；API 响应文案/错误码不变。未把「密钥不匹配 vs 密文损坏」区分回显（仅服务端 WARN）。

### V-4 服务端诊断 WARN 格式（测试密钥）

`mvn -q test` 控制台原始行（GBK 控制台字节经 `iconv` 解码；指纹来自运行时随机测试密钥）：

```text
21:17:28.606 [main] WARN com.verbot.common.util.AesUtils -- API Key 解密失败 keyFp=16ce0f95 cipherFp=01b9e23e（可能因加密密钥与当前 API_KEY_SECRET 不一致，如重启后密钥变化；请用 provision-api-key-secret.ps1 固定密钥后重建 api_keys）
21:17:28.612 [main] WARN com.verbot.common.util.AesUtils -- API Key 解密失败 keyFp=a0f6b9d7 cipherFp=44c6c60f（可能因加密密钥与当前 API_KEY_SECRET 不一致，如重启后密钥变化；请用 provision-api-key-secret.ps1 固定密钥后重建 api_keys）
```

start() 上下文（`AgentServiceImpl.java:467-468`）：

```java
log.warn("Agent 启动解密 API Key 失败 agentId={} keyId={} keyFp={}（对外消息不变）",
        agentId, apiKey.getId(), aesUtils.keyFingerprint());
```

单测 `decrypt_failure_warns_with_fingerprints_only` 断言：恰好 1 条 WARN；含 `keyFp=<解密方指纹>`、`cipherFp=<SHA-256(密文 Base64) 前 8 hex>`、`provision-api-key-secret.ps1`；**不含**密钥 A/B 的 Base64/hex、明文、完整密文。

### V-5 启动告警不阻断

`CryptoConfig.java:53-62`：

```java
AesUtils aesUtils = new AesUtils(keyMaterial);
if (aesUtils.isConfigured()) {
    log.info("API Key 加密密钥已配置 keyFp={}", aesUtils.keyFingerprint());
} else {
    log.warn("API_KEY_SECRET / VERBOT_API_KEY_AES_KEY 均未配置：API Key 加解密不可用，"
            + "发起对话将报『未配置』。请运行 scripts/provision-api-key-secret.ps1 或设用户环境变量。");
}
return aesUtils;
```

- 两分支都 `return aesUtils`，无 throw/fail-fast → 不阻断启动（沿用原 :26-27 语义）。
- 已配置时打印 info `keyFp=`，可跨重启比对是否同一密钥（不可逆指纹）。
- 本卡白名单仅允许 AesUtilsTest，CryptoConfig 无单独测试；以源码自查 + `mvn test` 编译通过为准。

### V-6 稳定供给路径

**(a) provision 首次运行**（控制台为 GBK，下列文本经 `iconv -f GBK -t UTF-8` 解码；stdout 已核实无密钥值）：

```text
[OK] 已生成稳定 API_KEY_SECRET 到：C:\Users\Lenovo\Desktop\Verbot\scripts\.api-key-secret.local（已 gitignore，值不显示）。
     后续路径（二选一，由用户裁决）：
     A) 保持现状：scripts/verify-runtime.ps1 会优先读取该文件（稳定，跨重启一致）；
     B) 设为持久用户环境变量（示例，值不经过 stdout）：
        [Environment]::SetEnvironmentVariable('API_KEY_SECRET', (Get-Content -LiteralPath 'C:\Users\Lenovo\Desktop\Verbot\scripts\.api-key-secret.local' -Raw).Trim(), 'User')
     注意：固定密钥后，此前用随机密钥加密的 api_keys 行需重新录入 Key（重建行）。
PROVISION_EXIT=0
```

生成文件信息（只列形态，不贴内容）：`44 bytes`（Base64(32B)）。
泄露扫描：provision stdout 中 40+ 位 Base64 形态串计数 = `0`。

**(b) 幂等/不覆盖**：重复运行 `[SKIP] 已存在稳定密钥文件…（值不显示，不覆盖）`，`FILE_UNCHANGED=yes`；
env 已存在（dummy 占位值）→ `[SKIP] 当前会话已存在 API_KEY_SECRET…`，`FILE_UNCHANGED=yes`，退出码 0。

**(c) .gitignore**：

```diff
+# ---------- SE-1：稳定 API_KEY_SECRET 本地文件（禁止入库） ----------
+# scripts/provision-api-key-secret.ps1 生成的持久密钥文件；verify-runtime.ps1 会读取它
+scripts/.api-key-secret.local
```

```text
git check-ignore -v scripts/.api-key-secret.local
.gitignore:93:scripts/.api-key-secret.local	scripts/.api-key-secret.local
```

**(d) verify-runtime 优先级实跑**：为避免触发服务启动，用临时 harness 从 `scripts/verify-runtime.ps1` **原文行切片**（:90 至 `function Write-Head` 前）写入临时子脚本执行，`$PSScriptRoot` 指向临时目录（语义等同 scripts 目录），输出：

```text
===== MODE=env =====
[NOTE] API_KEY_SECRET supplied by environment (value never printed).
RESULT mode=env source=env envLen=33 envIs32Bytes=False envMatchesFile=False injected=False fileExists=False
EXIT=0
===== MODE=file =====
[NOTE] API_KEY_SECRET loaded from scripts/.api-key-secret.local (value never printed).
RESULT mode=file source=file envLen=44 envIs32Bytes=True envMatchesFile=True injected=False fileExists=True
EXIT=0
===== MODE=random =====
[WARN] API_KEY_SECRET missing: a process-local RANDOM secret is used for THIS RUN ONLY (value never printed).
[WARN] Persistent api_keys rows encrypted with any previous secret will FAIL to decrypt after restart.
[WARN] Run scripts/provision-api-key-secret.ps1 to fix a stable key, or set user env API_KEY_SECRET.
RESULT mode=random source=random envLen=44 envIs32Bytes=True envMatchesFile=False injected=True fileExists=False
EXIT=0
```

结论：`env > file > random`；file/env 时 `injected=False`（收尾不清空，仅随机清空）；random 32 字节且 3 行响亮告警。
（完整 verify-runtime 未执行：会启动/停止 Java/Python 服务，超出本卡禁令；真后端 E2E 交主控。）

### V-7 不泄密自查

```text
# 白名单文件 + diff 的 40+ 位 Base64 形态扫描
grep -R -n -E '[A-Za-z0-9+/]{40,}={0,2}' <8 个白名单文件> | wc -l
0

# 脚本对 API_KEY_SECRET 的引用（全部为存在性判断/写入，无 echo）
scripts/verify-runtime.ps1:96   $script:ApiKeySecretSource = if ([string]::IsNullOrWhiteSpace($env:API_KEY_SECRET)) { 'none' } else { 'env' }
scripts/verify-runtime.ps1:98   if ([string]::IsNullOrWhiteSpace($env:API_KEY_SECRET) -and (Test-Path ...)) {
scripts/verify-runtime.ps1:101        $env:API_KEY_SECRET = $fileSecret.Trim()
scripts/verify-runtime.ps1:106  if ([string]::IsNullOrWhiteSpace($env:API_KEY_SECRET)) {
scripts/verify-runtime.ps1:109      $env:API_KEY_SECRET = [Convert]::ToBase64String($secretBytes)
scripts/verify-runtime.ps1:1179 if ($script:ApiKeySecretInjected) { $env:API_KEY_SECRET = $null }
scripts/provision-api-key-secret.ps1:27 if (-not [string]::IsNullOrWhiteSpace($env:API_KEY_SECRET)) {
```

- 全程未读取/回显 `API_KEY_SECRET` / `DASHSCOPE_API_KEY` / `JWT_SECRET` 的真实值；只判断存在性。
- 将本报告自身纳入同一扫描后有 4 处命中，均为 `java/src/...` **文件路径**（Base64 字符集含 `/` 导致的误报：`java/src/test/java/com/verbot/common/util/AesUtilsTest` 等），无密钥形态串。
- 测试密钥运行时随机生成，不打印；日志仅不可逆指纹（8 hex）+ `cipherFp`。
- 验证生成的 `scripts/.api-key-secret.local` 已删除，`git status` 不含任何密钥文件（该路径亦已被 ignore）。
- 本报告不含任何密钥明文/可逆材料。

### V-8 单测全绿

```text
$ "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test
MVN_EXIT=0
classes=47 tests=403 failures=0 errors=0 skipped=0
```

（聚合自 `backend-java/target/surefire-reports/*.txt`：既有 397 + 新增 6 = 403；失败=0、错误=0。）
AesUtilsTest：`Tests run: 6, Failures: 0, Errors: 0, Skipped: 0`。

### V-9 工作区自查（相对开工快照）

```text
开工快照：
?? doc/电子规划/se/

收工 status：
 M .gitignore
 M backend-java/src/main/java/com/verbot/agent/service/AgentServiceImpl.java
 M backend-java/src/main/java/com/verbot/common/config/CryptoConfig.java
 M backend-java/src/main/java/com/verbot/common/util/AesUtils.java
 M scripts/verify-runtime.ps1
?? backend-java/src/test/java/com/verbot/common/        （仅 util/AesUtilsTest.java，已核对）
?? doc/电子规划/se/                                     （快照内既有）
?? scripts/provision-api-key-secret.ps1
```

- 全部落在卡 §1 白名单；无 commit/push/stash/checkout/reset/clean；无 stage。
- 未重启/kill 服务；未起真壳；未写库（仅只读 `SELECT COUNT/MIN/MAX`）。

---

## 5. 上报主控 / 用户（停手上报项）

1. **密钥策略需用户裁决**（§3）：A=持久用户 env（推荐，覆盖所有启动路径） vs B=gitignored 本地文件（仅 verify-runtime 自动读取）。本卡不替用户设置持久 env，也未保留验证时生成的密钥文件。
2. **既有 api_keys 行**：库中现有 2 条（`2026-11-07 23:41:28` / `2026-11-15 15:16:35`）。无法在不持有原密钥的前提下判定其密文是否由旧随机密钥加密；若用户在固定新密钥后遇到 50001「API Key 解密失败」，这 2 行需**重新录入 Key（重建行）**。本卡不自行删/改库行。
3. **真后端 E2E**：live `:8082` 不热更；本卡按纪律未重启服务、未跑真后端，验收以 `mvn -q test` + 源码自查为准。端到端（启动 Agent 解密成功）由主控在门禁执行（需用户授权重启）。
4. 根因未被推翻；未触发「改算法/改对外消息/改下发契约/碰 ApiKeyServiceImpl」停手条件。

---

## 6. 披露与残余事项

- **Windows PowerShell 5.1 编码坑**：新建 `provision-api-key-secret.ps1` 首次无 BOM，PS 5.1 按 ANSI 解析导致中文串破坏语法；已用 .NET 以 UTF-8+BOM 重写（内容不变）。两个脚本 AST 解析错误均为 0：
  `VERIFY_RUNTIME_PARSE_ERRORS=0` / `PROVISION_PARSE_ERRORS=0`。
- **证据方法披露**：V-6(d) 用临时 harness 执行真实行切片（非全文执行），仅为避免启动服务；完整脚本行为（服务段）未实测。
- **控制台 GBK**：Maven/JVM 控制台输出为 GBK，V-4 引用的 WARN 行经 `iconv -f GBK -t UTF-8` 解码后引用；原始字节已保留于本次会话日志。
- **指纹强度**：8 hex = 32 bit，仅用于关联/跨重启比对，不足以恢复 256-bit 密钥；`cipherFp` 同理只取密文 Base64 的 SHA-256 前 8 hex，不输出密文全文。
- **未修** `test_wake.py` flake（按纪律披露不修）；未引用 L3。
- **未做**：前端任何改动；`ApiKeyServiceImpl` 加密逻辑；python-internal 契约；`parseKey` 取值规则；AES-256-GCM 参数。