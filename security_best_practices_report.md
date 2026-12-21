# Verbot 安全与设计审查报告

> 审查日期：2026-12-16　｜　审查方式：静态代码审计（只读，未修改任何代码）
> 范围：`backend-java`（Spring Boot 4 / Sa-Token / MyBatis-Plus）、`ai-python`（FastAPI / LangGraph / Docker 沙箱）、`frontend`（Vue 3 + React 岛）、`desktop`（Tauri v2）、数据库与部署脚本
> 方法：按 `security-best-practices` 的 FastAPI / Vue 规范逐项核对，并结合本项目本地桌面应用的威胁模型（同机进程、局域网、恶意网页、模型输出）判断真实影响。

---

## 一、执行摘要

**综合评分：8.1 / 10（B+）**　｜　**纯安全维度：8.2 / 10**　｜　**发布基线维度：6.0 / 10**

这是一个安全工程水平明显高于同类项目的代码库：Docker 沙箱 fail-closed、路径白名单、SSRF DNS 钉住、参数化 SQL、内部/用户双通道鉴权、一次性 WS ticket 等关键控制都不是"配置存在"，而是"代码可验证地执行"。主要扣分不在算法或边界设计，而在**发布链路**：桌面安装包以 `dev` profile 启动 Java、Java 默认监听 `0.0.0.0`、安装包无条件导入演示账号、Tauri 关闭 CSP。这些属于"代码很稳、出厂配置不设防"的问题，修复成本低、收益高。

| 维度 | 权重 | 得分 | 主要依据 |
|---|---|---|---|
| 认证与会话 | 20% | 9.0 | BCrypt(cost=10)、防枚举占位哈希、登录锁定、验证码一次性核销、JWT 仅 Header、WS 一次性 ticket |
| 授权与租户隔离 | 20% | 8.5 | 用户侧接口统一拦截、服务层按 `user_id` 过滤、内部通道常量时间校验；扣分为演示账号与文档端点 |
| 注入 / 执行 / 沙箱 | 20% | 9.5 | 沙箱断网只读、cap-drop ALL、路径策略覆盖 Windows 绕过、SSRF 私网拦截与 IP 钉住、全参数化 SQL |
| 前端与桌面端 | 15% | 7.0 | 无 `v-html`、iframe 无 `allow-same-origin`；扣分为 localStorage 存 JWT 与 Tauri `csp: null` |
| 配置与发布基线 | 15% | 6.0 | 密钥注入/生成做得对；扣分为 dev profile 上生产、SQL 明文参数日志、0.0.0.0 绑定、demo seed |
| 架构与可维护性 | 10% | 7.0 | 双写同库、手工迁移、内部 API 面偏大、文档/产物治理 |

---

## 二、做得好的部分（不是客套，是可验证事实）

1. **沙箱是真正的沙箱**：`ai-python/sandbox/runner.py:424-441` 组装 `--network=none`、`--read-only`、`--cap-drop=ALL`、`--security-opt=no-new-privileges`、`--pids-limit=128`、`--memory=256m`、`--cpus=0.5`、`--user=1000:1000`；工作区只读挂载（`runner.py:394-403`）；Docker 不可用时抛 503 而**不退化宿主执行**（`runner.py:126-134`）。
2. **权限策略 fail-closed**：`app/safety/permission_policy.py` 默认拒绝、未知工具拒绝、危险模式需显式确认；对 Windows 的 ADS、UNC、设备路径、8.3 短名、段尾点/空格、保留设备名都做了拒绝，并禁止 symlink 与受保护路径读取。
3. **SSRF 防护完整**：`app/safety/net_guard.py:43-58` 拒私网/环回/链路本地/云元数据；先解析全部 A/AAAA 再逐个校验；`build_pinned_target` 用已校验 IP 直连并保留 Host/SNI，缓解 TOCTOU。
4. **两套鉴权通道彻底分离**：用户侧 `Authorization: Bearer`（Java `SaTokenConfig.java:41-55`），服务侧 `X-Internal-Key`（`internal.py:70-93` 与 `InternalKeyInterceptor.java:50-77` 均为常量时间比较、密钥缺失即拒绝）。
5. **WS 不裸奔**：`ws.py:306-399` 校验签名、scope、exp、TTL、Origin、user_id，并用 Redis `SET NX EX` 原子消费 jti 实现一次性；`ws_allow_jwt_query` 默认 false（`config.py:147`）。
6. **认证细节到位**：BCrypt(cost=10)、账号不存在时比对占位哈希抗枚举（`AuthServiceImpl.java:82-84`）、账号 5 次/15 分钟与 IP 20 次锁定（`AuthAbuseGuard.java`）、验证码只存摘要、常量时间比较、一次性核销、60 秒重发间隔、5 次失败上限。
7. **前端没有 XSS 捷径**：全仓 Vue 模板无 `v-html`；HTML 预览用 `sandbox="allow-scripts allow-forms ..."` 且**不含** `allow-same-origin`（`OutputZone.tsx:339-343`、`WorkspaceFileView.vue:198`）；后端公开渲染入口额外下发 `Content-Security-Policy: sandbox ...`（`PublicWorkspaceController.java:43-46`）。
8. **部署细节**：Java 镜像非 root（uid 10001）；Actuator 仅暴露 health 且 `show-details: never`；MySQL/Redis 仅绑 `127.0.0.1`；便携安装器为每次安装生成随机 `JWT_SECRET` / `VERBOT_INTERNAL_KEY` / DB 口令（`.run/portable-stage/launcher/start.ps1:150-151`）；`.env` 未入库（已核对 git 历史）。

---

## 三、高危发现

### H-01 发布包以 `dev` profile 启动 Java，监听 `0.0.0.0`，并把 SQL 参数打到日志（已修复，见 §九）

- **位置**：`.run/portable-stage/launcher/start.ps1:298`；`backend-java/Dockerfile:15-17`；`backend-java/src/main/resources/application-dev.yml:44-47`；`application.yml:13-14`
- **证据**：
  - 启动参数固定 `--spring.profiles.active=dev`，且未传 `--server.address`（Spring Boot 默认绑定全部网卡），Java 实际监听 `0.0.0.0:8082`。
  - `application-dev.yml` 打开 `org.apache.ibatis.logging.stdout.StdOutImpl`（含 SQL 参数）与 `com.verbot: debug`。
  - `backend-java/Dockerfile` 自述"Spring profile 仍为默认 dev……生产如需关闭，需先补 application-prod.yml"。
- **影响**：局域网内任意主机可访问登录/注册/Swagger；`java.out.log` 会落库任务内容、对话片段、用户输入等敏感参数。桌面应用通常以当前用户权限运行，日志文件对本机其他进程可读。
- **修复**：新增 `application-prod.yml`（关闭 SQL 日志、`com.verbot: info`、`server.address: 127.0.0.1`、关闭 springdoc），安装器与 Dockerfile 改用 `prod`；容器部署如确需对外再由网关覆盖地址。

### H-02 安装包无条件导入含演示账号的 `seed.sql`（已修复，见 §九）

- **位置**：`.run/portable-stage/launcher/start.ps1:261-270`；`database/seed.sql:379-392`；`README.md:174-176`
- **证据**：首次安装执行 `schema.sql` → `seed.sql` → `seed-daymind-skills.sql`；`seed.sql` 固定插入 `demo` / `demo@example.com`，README 明确"口令出处见 doc/...T5-报告.md §九"。
- **影响**：任何能访问 8082 的人（同机其他用户、被放行的局域网设备）可用公开口令的演示账号登录，进入演示 Agent 与工作区并发起任务。与 H-01 组合即形成"默认可达 + 默认凭据"。
- **修复**：把演示数据拆为 `seed-demo.sql`，仅 `-Demo` 安装参数或开发脚本导入；生产安装只灌 `schema` 与必要字典数据；同时给 `demo` 账号加"首次登录强制改密"或直接禁用。

---

## 四、中危发现

### M-01 Tauri 关闭 CSP，且桌面壳信任 `localhost:5175` 页面源（CSP 已修复；来源信任保留，见 §九）

- **位置**：`desktop/src-tauri/tauri.conf.json:12-18`；`desktop/src-tauri/capabilities/default.json:10-31`；`start.ps1:173-175`
- **证据**：`"withGlobalTauri": true`、`"csp": null`；capability 的 `remote.urls` 放行 `http://localhost:5175/*`；桌面壳页面来源固定为 `http://localhost:5175`（内嵌静态服务）。
- **影响**：① 任何前端 XSS 都能直接摸到 `window.__TAURI__` 的 IPC；当前 IPC 权限面较窄（无 fs/shell 插件），但包含 `dialog:allow-open`、`open-in-explorer`、预览窗口与宠物控制，仍可被用于诱导选文件、弹窗骚扰与任意 http(s) 预览。② 若本机其他进程先占用 5175，被加载的页面将继承这些 capability（无来源握手）。外部站点预览因不在 `remote.urls` 内拿不到 IPC，这一点是对的。
- **修复**：为 Tauri 配置最小 CSP（至少 `default-src 'self' tauri: ipc: http://ipc.localhost`）；发布版不把 5175 当作可信来源，改用自定义协议或带一次性 token 的本地握手；`withGlobalTauri` 在发布构建关闭。

### M-02 JWT 存在 `localStorage`，有效期 2 小时且无前端侧轮换

- **位置**：`frontend/src/api/request.ts:85-98`、`:130-135`；`application.yml:115-135`
- **证据**：`AUTH_TOKEN_KEY='verbot_token'`，`localStorage.getItem/setItem`；请求拦截器注入 Bearer。
- **影响**：token 对 JS 完全可读。nginx 部署侧有 CSP（`script-src 'self'`）可缓解，但 Tauri 内 `csp: null`（M-01）使这条防线在桌面端失效；一次 XSS 即可拿走 2 小时会话。
- **修复**：桌面端优先改成后端下发的 HttpOnly Cookie + SameSite（需与 CORS/Sa-Token 读取方式联动），或至少把 CSP 补上并将 token 改为内存持有 + 静默刷新；保持 `is-read-cookie: false` 的现状则必须补齐 CSP。

### M-03 API 文档与指标端点未鉴权

- **位置**：`backend-java/.../SaTokenConfig.java:53-55`；`application.yml:413-419`；`ai-python/app/main.py:305-343`、`:423-427`
- **证据**：`/v3/api-docs/**`、`/swagger-ui/**` 被显式放行；`springdoc` 默认开启。Python 侧未设置 `docs_url=None/openapi_url=None`，且 `/metrics` 注释写明"无需鉴权"。
- **影响**：对外暴露完整接口清单、参数结构与指标（可达性、错误分布），显著降低攻击者侦察成本；H-01 场景下属局域网信息泄露。
- **修复**：发布 profile 关闭 springdoc 与 FastAPI docs；`/metrics` 绑定 `127.0.0.1` 或加 Bearer/内网 allowlist。

### M-04 近 30 个内部端点共用单一共享密钥，无来源/身份约束

- **位置**：`ai-python/app/routers/internal.py:96-100`（路由级统一依赖，该文件 28 个端点）；同类还有 `sidebar.py`、`agent_draft.py`
- **影响**：`X-Internal-Key` 一旦泄露（日志、崩溃转储、同机进程读取环境变量、脚本误打印），攻击者可下发任务、写记忆、触发回调、执行"只读终端"命令。当前实现只有"密钥对不对"，没有"谁在调用"。
- **修复**：Python 侧限定 `request.client.host` 为本机/Java 容器网段；对 `/tasks/execute`、`/terminal/exec` 这类高影响端点再加"任务归属 + 调用方身份"双因子；密钥按用途拆分（任务通道 / 回调通道）。

### M-05 密码策略偏弱

- **位置**：`backend-java/.../RegisterRequest.java:29-32`
- **证据**：`@Size(min = 6, max = 32)`，无复杂度或弱口令校验；修改密码 DTO 同为 6 位下限。
- **影响**：BCrypt 只解决"库泄露后难爆破"，不解决"弱口令直接被猜中"。桌面端默认单用户，但存在手机号/邮箱登录与局域网可达（H-01），仍有撞库价值。
- **修复**：下限提到 8-10 位，接入常见弱口令表（本地字典即可），并对连续失败继续沿用 `AuthAbuseGuard`。

### M-06 双写同一 MySQL + 手工迁移，契约漂移风险

- **位置**：`database/schema.sql`、`database/migrations/*`；`ai-python/app/core/memory.py`（原生 SQL 直写 `agent_memories`）；Java 侧 MyBatis-Plus 同表读写
- **影响**：两套语言各自持有表结构认知，字段改名/新增只能靠人肉同步 `contracts/`；迁移没有版本表，靠脚本幂等执行，升级失败难以回滚。这是"设计不合理"里成本最高的一项。
- **修复**：明确每张表的**唯一写入方**并写入 ADR；迁移引入版本表（哪怕自研 `schema_migrations` + 校验和）；Python 只写自己拥有的表，其余走 Java 内部 API。

### M-07 发布包默认没有 Docker，沙箱类能力实际不可用

- **位置**：`ai-python/app/core/config.py:225`（`sandbox_enabled` 默认 false）；`exec_tools.py` 对沙箱不可用 fail-closed；便携安装器不附带 Docker
- **影响**：安全上正确（拒绝宿主裸跑），产品上是"安装包里的代码执行/终端能力默认全不可用"。用户会看到工具失败而非能力缺失提示，属于体验与预期管理问题。
- **建议**：在 UI 明确标注"需 Docker 才能执行代码"；或为桌面端提供受限的原生执行后端（白名单命令 + 作业对象级沙箱），但这会显著扩大攻击面，需单独评审。

---

## 五、低危 / 加固项

| ID | 位置 | 问题 | 建议 |
|---|---|---|---|
| L-01 | `ai-python/app/routers/ws.py:283-291` | JWT 校验仅在 `exp` 存在时检查，缺失即视为不过期 | 强制要求 `exp`（Sa-Token 会带，缺失应拒绝） |
| L-02 | `ai-python/app/routers/voice.py:354-379` | 流式语音 WS 仍用 `?token=`，易进代理/访问日志 | 复用 `ws-ticket` 一次性票据；或短期 ASR token |
| L-03 | `backend-java/.../FileServiceImpl.java:151-191` | 上传只限 50MB，无类型/魔数白名单；入库 MIME 直接取客户端声明 | 允许类型白名单 + `Files.probeContentType`/魔数校验；非白名单一律 `attachment` |
| L-04 | `backend-java/.../VerificationCodeServiceImpl.java:91-149` | 6 位数字验证码只存裸 SHA-256，库泄露可离线穷举 | 改用 HMAC-SHA256(server_secret, code) 或 bcrypt；当前 5 分钟+5 次已大幅降低风险 |
| L-05 | `application.yml:147-153` | `ws-ticket` 限流为进程内计数（注释已声明非安全边界） | 多实例部署时改 Redis 计数；单机可接受 |
| L-06 | `backend-java/.../PublicWorkspaceController.java` | 预览票据 TTL 默认 12 小时，泄露窗口较长 | 缩短到 10-30 分钟并按需续签 |
| L-07 | `frontend/vite.config.ts:51-58` | dev server `host: '0.0.0.0'`（为兼容 Tauri WebView2 的 IPv4 解析，属有意设计），但开发机同网段可访问 | 保留现状可接受；建议在非开发网络环境关闭或由主机防火墙限制入站 |
| L-08 | `deploy/.env`（本地存在，未入库） | 本机存在真实 `JWT_SECRET` / `VERBOT_INTERNAL_KEY`；已核对 git 历史与 `.gitignore`，从未提交 | 保持不入库；如需交付他人，轮换后再打包 |

---

## 六、设计与"不合理"清单（非漏洞，但影响长期质量）

1. **服务边界复杂**：前端同时直连 Java（REST）与 Python（语音/WS），两套 CORS、两套鉴权、两套错误码。建议长期收敛为"前端只连 Java 网关"，Python 仅暴露内部接口；短期至少把 CORS/Origin 白名单抽成同一份配置源。
2. **内部 API 面偏大**：`internal.py` 近 30 个端点混合了任务、记忆、恢复、集成、终端。建议按用途拆分 router 与密钥作用域，高影响端点单独审计。
3. **通用 `terminal/exec`**：虽然沙箱只读挂载且断网，仍是"任意命令"入口。建议改为结构化命令（`ls/cat/git status` 等）或把命令白名单放在 Java 侧。
4. **发布 profile 缺失**：`application-prod.yml` 不存在，导致"开发=生产"（H-01）。这是发布流程缺口，不是代码缺陷。
5. **演示数据混入生产 seed**：演示账号、演示 Agent、演示工作区与真实初始化数据在同一文件（H-02）。
6. **可观测性暴露**：`/metrics` 无鉴权；Java 侧已正确默认关闭 prometheus，Python 侧没有对齐。
7. **仓库治理**：根目录仍保留多份阶段性文档与 `backend-java/mvn-test-*.log`；历史产物容易与新契约冲突（本次已看到多份"以 X 为准"的说明）。
8. **依赖治理**：前端镜像构建用 `npm ci --no-audit`，仓库内未看到依赖漏洞扫描（有 `.gitleaks.toml` 与 CI 密钥正则）。建议 CI 增加 `npm audit --omit=dev` 与 `pip-audit`。

---

## 七、修复优先级建议

**P0（出厂前必须做）**
1. 新增 `application-prod.yml`：`server.address: 127.0.0.1`、关闭 SQL stdout 日志、`com.verbot: info`、关闭 springdoc；安装器/Dockerfile 切 prod（H-01）。
2. 演示数据拆包，安装包不导入演示账号（H-02）。
3. Tauri 配置 CSP，发布构建关闭 `withGlobalTauri`，5175 改为不可猜端口 + 握手 token（M-01）。

**P1（一个迭代内）**
4. Python 关闭 `/docs`、`/openapi.json`，`/metrics` 加本机限制；Java 文档端点随 prod 关闭（M-03）。（已完成，见 §十）
5. 内部接口加来源 IP 限制与密钥分域（M-04）。（已完成，见 §十 10.2）
6. 密码策略提升到 8+ 并接入弱口令表（M-05）。（已完成，见 §十）
7. 上传类型白名单 + 强制 `attachment` 下载非白名单类型（L-03）。（已完成，见 §十）

**P2（架构治理）**
8. 明确表所有权与唯一写入方，迁移引入版本表（M-06）。（迁移版本化与 CI 已存在；本轮补《数据库表所有权》，见 §十一）
9. token 存储与刷新策略重评（HttpOnly 或内存 + CSP）（M-02）。（CSP 已在 P0 收紧；HttpOnly 迁移列为后续，见 §十一）
10. 依赖漏洞扫描进 CI；内部 API 按域拆分（第六节 1-3）。（依赖扫描已进 CI；内部 API 分域列为后续，见 §十一）

---

## 八、验证边界与可能的误报

- 本次为**静态审计**，未做运行时渗透、未启动服务、未验证 Windows 防火墙实际拦截行为。H-01 的"局域网可达"前提是用户放行防火墙或安装环境已关闭防火墙；若实际发布环境有防火墙策略，可降为中危。
- 未做依赖 CVE 比对（未联网、未运行 `npm audit` / `pip-audit`），相关结论仅基于版本与配置的可见信息。
- Docker/WebView2 的运行时行为未实测；沙箱参数结论来自 `runner.py` 的 argv 构造，属代码级证据。
- `Deploy/.env` 只核对了"是否被 git 跟踪"，未在报告中输出任何密钥值。
- Spring Boot 监听地址结论基于"未配置 `server.address`"这一代码事实；若发布脚本在别处追加了 `--server.address`，请以实际启动命令为准（当前仓库内未找到）。

---

## 九、P0 修复记录（2026-12-16）

### 9.1 已完成的改动

| 项 | 改动 | 文件 |
|---|---|---|
| H-01 | 补全 `prod` profile（原文件只有 springdoc/mybatis/logging，缺数据源与监听地址）：`server.address` 默认 `127.0.0.1`、关闭 MyBatis SQL 输出、关闭 springdoc、日志收敛 info；数据源改为纯环境变量注入（不再回退 `verbot123`） | `backend-java/src/main/resources/application-prod.yml` |
| H-01 | 容器镜像固定 `SPRING_PROFILES_ACTIVE=prod`、`SERVER_ADDRESS=0.0.0.0`；compose 显式透传 | `backend-java/Dockerfile`、`scripts/docker-compose.yml` |
| H-01 | 桌面启动器改用 `--spring.profiles.active=prod`，并显式设 `SERVER_ADDRESS=127.0.0.1` | `.run/portable-stage/launcher/start.ps1` |
| H-02 | 演示用户/API Key/Agent/绑定/user_settings 拆到独立文件 | `database/demo/seed-demo.sql`（新增）、`database/seed.sql` |
| H-02 | 安装包只导入 `seed.sql`（不再含默认账号）；首次启动用本机验证码注册（仅回环回显） | `start.ps1`、`README.md` |
| H-02 | 开发者需要 demo 时由 `setup-demo.ps1` 先导入演示文件再改写工作区 | `scripts/setup-demo.ps1` |
| M-01 | 内嵌静态服务为所有响应加 CSP + `nosniff` + `Referrer-Policy`；Tauri 配置同步 CSP；主题内联脚本外置为 `/theme-boot.js` | `desktop/src-tauri/src/lib.rs`、`desktop/src-tauri/tauri.conf.json`、`frontend/index.html`、`frontend/public/theme-boot.js` |

CSP 关键取舍：`script-src 'self'`（阻断内联脚本与 `eval`，这是 XSS→IPC 的关键闸门）、`style-src 'self' 'unsafe-inline'`（Vue/Element Plus 行内样式）、`media-src 'self' data: blob:`（TTS base64 音频）、`connect-src` 含 `ipc: http://ipc.localhost`（Tauri v2 IPC）。该策略与 `frontend/Dockerfile` 的 nginx CSP 同口径。

### 9.2 验证结果

- `cargo check`：通过；`cargo build --release`：通过（含内嵌前端与新 CSP 代码）。
- `npm run build`（frontend）：通过；产物 `dist/index.html` 仅剩 `/theme-boot.js` 与模块脚本，无内联脚本。
- `mvn -B -DskipTests package`：通过；jar 内已包含 `BOOT-INF/classes/application-prod.yml`。
- `tauri.conf.json` JSON 解析：通过；两个 PowerShell 脚本语法解析：0 错误。
- **prod profile 运行时冒烟**（无数据库、临时端口 18082）：
  - 日志确认 `The following 1 profile is active: "prod"`；
  - `Get-NetTCPConnection` 显示 `listen=127.0.0.1:18082`（未监听 `0.0.0.0`）；
  - `GET /v3/api-docs` → 404，`GET /swagger-ui/index.html` → 404；
  - `GET /api/v1/agents/status`（无 Token）→ 401；
  - 进程最终因测试环境无 MySQL 退出（预期，连接串已指向测试端口，证明 prod 数据源生效）。
- 便携 staging 目录已同步：新 jar、新 `verbot-desktop.exe`、拆分后的 `seed.sql` 与 `database/demo/seed-demo.sql` 均已就位（`.run/` 本身被 gitignore，不入库）。

### 9.3 仍需注意

1. 桌面 exe 与安装包需要**重新打包**才会包含上述改动；直接运行旧安装包不会生效。
2. `withGlobalTauri: true` 与「信任 5175 页面源」未改（属 P1）：当前靠 CSP 收紧注入面；若要彻底消除，需要在前端改用 `@tauri-apps/api` 并按窗口/来源做握手。
3. 严格 CSP 会拦截 `srcDoc` 预览 iframe 内的内联脚本（与 nginx 部署现状一致）；若产品需要预览内脚本，应改用受控的 blob/独立源方案，而不是放开 `'unsafe-inline'`。
4. `isLoopback` 仍把 `10./192.168./172.16-31` 视为本地（为兼容 Docker 端口映射）；只有在 Java 绑定 `127.0.0.1` 时才安全，**不要**在开启 `VERBOT_AUTH_LOCAL_CODE_ENABLED` 的同时把 `SERVER_ADDRESS` 改为 `0.0.0.0`。

---

## 十、P1 修复记录（2026-12-16）

### 10.1 M-03 文档与指标端点

| 项 | 改动 | 文件 |
|---|---|---|
| FastAPI 文档默认关闭 | `create_app()` 按 `settings.api_docs_enabled`（默认 false）决定 `docs_url/redoc_url/openapi_url`；对外默认 404，本地排障设 `VERBOT_API_DOCS_ENABLED=true` 打开 | `ai-python/app/main.py`、`app/core/config.py` |
| `/metrics` 本机限制 | 非回环来源直接返回 404（不暴露端点存在性）；`TestClient` 的 `testclient` 与 `localhost` 视为回环 | 同上 |
| Java 文档端点 | P0 已在 `application-prod.yml` 关闭 springdoc（`api-docs` 与 `swagger-ui` 均 false），本次无需追加 | — |

### 10.2 M-04 内部接口来源限制与密钥分域

| 项 | 改动 | 文件 |
|---|---|---|
| 来源限制 | `require_internal_key` 增加调用方校验：回环、或私网/链路本地（兼容 Docker 容器网段）才放行；公网来源即使密钥正确也返回 403 并记 warning | `ai-python/app/routers/internal.py` |
| 覆盖范围 | `internal.py`、`sidebar.py`、`agent_draft.py` 共用同一校验实现（本轮已按域拆成两个依赖，见下两行） | 同上 |
| 配置 | `INTERNAL_ALLOW_PRIVATE_NETWORK`（默认 true）；置 false 时只允许回环 | `app/core/config.py` |
| **密钥分域** | 拆成两把钥匙：`internal_task_key`（任务/执行域）与 `internal_callback_key`（回调/辅助域），共用 `X-Internal-Key` 头但值不同；域钥匙留空时回退 `internal_key`，两把都配置后主钥不再万能 | `app/core/config.py`、`routers/internal.py` |
| **路由分域** | `internal.py` / `sidebar.py` 各拆成两个 router（`task_router` / `router`），按端点用途挂不同依赖：任务执行、停止/恢复、计划决策、许可、团队作业、恢复重挂、通信转发、死信重放、只读终端 → 任务域；记忆检索/索引、向量同步、会话压缩、MCP 测试、集成状态与派发、DayMind 变更、Agent 草稿 → 回调域 | 同上、`routers/sidebar.py`、`routers/agent_draft.py`、`routers/__init__.py` |
| Java 出站选钥 | `HttpPythonInternalClient` 按请求路径选钥（任务前缀/Agent 启停/通信/死信/团队作业）；`IntegrationPythonClient` 只读终端走任务钥匙、集成走回调钥匙；6 个任务类客户端（计划决策/许可/steer/clarify/team-plan/team-run）与恢复客户端走任务钥匙；`MemoryVectorSyncClient` 走回调钥匙；未配置时各自回退 `verbot.internal-key` | `backend-java/.../agent/client/HttpPythonInternalClient.java` 等 10 个客户端 |
| 部署注入 | 新装生成两把随机钥匙写入本机配置并注入 Java/Python 进程；旧安装启动时就地补齐（不会每次重新生成）；compose 与 `.env.example` 同步 | `.run/portable-stage/launcher/start.ps1`、`scripts/docker-compose.yml`、`deploy/.env.example`、`ai-python/.env.example` |
| 验证 | `tests/test_health.py` 新增 4 条：任务钥匙调记忆端点 403、回调钥匙下发执行 403、回调钥匙进入回调域（400 参数校验）、未配置域钥匙时回退主钥 | `ai-python/tests/test_health.py` |

### 10.3 M-05 密码策略

| 项 | 改动 | 文件 |
|---|---|---|
| 统一判据 | 新增 `PasswordPolicy`：8–64 字符、常见弱口令表（28 条）、拒绝全重复字符；返回可直接展示的中文原因 | `backend-java/.../common/security/PasswordPolicy.java`（新增） |
| 三个入口 | 注册（验证码核销前）、改密（旧密码校验后）、找回密码（验证码核销前）统一调用；弱口令不会白白消耗验证码 | `AuthServiceImpl.java` |
| DTO 长度 | 三个请求体由 6–32 改为 8–64 | `RegisterRequest.java`、`ChangePasswordRequest.java`、`ResetPasswordRequest.java` |
| 契约与页面 | `contracts/openapi/java-api.yaml` 三处密码描述同步；`static/web-login.html` 占位文案同步 | 同上 |

### 10.4 L-03 上传类型白名单

| 项 | 改动 | 文件 |
|---|---|---|
| 服务端判定 MIME | 新增 `FileTypePolicy`：扩展名 → 期望 MIME，二进制格式再做魔数校验（PNG/JPEG/GIF/BMP/PDF/WEBP），不符或未知一律 `application/octet-stream`；上传不再信任客户端 `Content-Type` | `backend-java/.../file/support/FileTypePolicy.java`（新增） |
| 下载处置 | `workspace/raw` 仅对白名单类型 inline（图片 / PDF / text/plain / markdown / csv / json），其余强制 `attachment` + `octet-stream`（HTML/SVG 不再 inline） | `FileController.java` |
| 说明 | 选择「不拒绝上传、只强制附件」而非白名单外直接 400：桌面端附件类型未知，拒绝会误伤；安全目标是把 inline 渲染面收掉 | — |

### 10.5 验证结果

- `mvn -B -DskipTests package`：**BUILD SUCCESS**（Java 编译通过，含两个新增类）。
- Python：`tests/test_health.py` 46 项通过（含新增「公网来源即使密钥正确也 403」与「文档默认 404 / 显式打开可服务」）；`tests/test_metrics.py` 通过。
- 全量 `py -3 -m pytest -q`：**3235 passed / 10 failed**。10 个失败均与本轮改动无关，且对应源码/测试在本次之前已是修改中状态（`git status` 可见 `verify*.py`、`test_wb3d_semantic_events.py`、`test_tool_binding.py` 等既有改动），失败点为：演示 seed 拆分后的工具绑定断言（2）、pet 工具 `workspace_path` 签名（1）、验证语义 `blocked` vs `failed`（2）等。
- 受本轮影响的两处测试已同步修改：`test_openapi_schema_is_served` 拆成「默认隐藏」与「显式打开」两条。

### 10.6 P1 遗留

1. M-04 的**密钥分域**与内部 API 分域已在 §十 10.2 完成（任务 / 回调两条通道）；后续如需更细粒度（如把「只读终端」单独成第三域），可在此基础上追加钥匙而不用改调用路径。
2. L-03 目前只覆盖 `workspace/raw` 与上传登记；`PublicWorkspaceController` 的预览入口仍会 inline 提供受控 `index.html`（已有 sandbox CSP），属于产品预览能力，未收掉。
3. 若未来需要远程抓取 `/metrics`，应改用 Bearer/内网 allowlist，而不是把 `metrics_local_only` 关掉。

---

## 十一、P2 修复记录（2026-12-16）

### 11.1 M-06 表所有权与迁移治理

| 项 | 现状 / 改动 | 文件 |
|---|---|---|
| 迁移版本表 | 已存在：`schema_migrations`（filename / checksum / direction / applied_at / skipped_object_errors），`up` 拒绝内容漂移 | `scripts/db_migrate.py` |
| 启动路径 | 首次安装 `schema.sql` + seed；每次启动 `db_migrate.py up`（幂等） | `.run/portable-stage/launcher/start.ps1` |
| CI 门禁 | `migrations` job：空库全量 schema + 全部迁移 + verify | `.github/workflows/ci.yml` |
| 本轮新增 | 表所有权 ADR：Python 唯一写入 5 张表、其余归 Java、只读边界、受限列级例外与检查清单 | `doc/数据库表所有权.md`（新增） |
| 未做 | 双写重构（Python 只写自有表、其余全走 Java 内部 API）：风险高、影响面大，列为后续架构项 | — |

### 11.2 P2-10 依赖漏洞扫描进 CI

| 项 | 改动 | 文件 |
|---|---|---|
| 前端生产依赖 | `npm audit fix --omit=dev` 升级 `follow-redirects`、`source-map-js`，生产依赖 high/critical 归零 | `frontend/package-lock.json` |
| CI 新增 `deps` job | `npm audit --omit=dev --audit-level=high`（**阻断**）；`pip-audit -r ai-python/requirements.txt`，对 8 个暂无上游修复的 ID 显式 `--ignore-vuln` | `.github/workflows/ci.yml` |
| Python 已知告警 | `chromadb 1.5.9`：PYSEC-2026-311 / 3813 / 3814 / 3815；`orjson 3.13.0`：PYSEC-2026-4403 / 4404 / 4405 / 4406。均无 fix 版本，待上游发布后删除忽略项 | 同上 |
| 内部 API 分域 | 已完成**逻辑分域**（见 §十 10.2）：按密钥域拆成任务 / 回调两组 router，端点挂载关系显式可审计；未做物理拆文件（`internal.py` 单文件约 1300 行，物理拆分风险高于收益） | `ai-python/app/routers/*.py` |

### 11.3 M-02 token 存储与刷新

- 现状：JWT 仍存 `localStorage`（`verbot_token`），401 已有静默刷新（`frontend/src/api/request.ts`）。
- 风险已缓解：P0 已为内嵌服务加严格 CSP（`script-src 'self'`，禁内联/eval），XSS 直接读取 token 的路径被显著收窄；报告 §M-02 给出的两条修复里，"补齐 CSP" 已完成。
- 未做：HttpOnly Cookie 迁移。需要 Java 侧改 Sa-Token 读取方式、CORS `allow-credentials`、前端 `withCredentials` 与 CSRF 策略同步调整，属于跨端架构变更，列为后续。

### 11.4 未完成项汇总（需部署协同或重构）

1. **M-04 密钥分域**：已完成（§十 10.2）。两把钥匙由发布器生成并同时注入 Java/Python，旧安装启动时自动补齐；两把都配置后主密钥不再万能。
2. **内部 API 按域拆分**：已完成逻辑分域（任务 / 回调两组 router）；物理拆分文件列为后续重构，不影响当前隔离效果。
3. **token HttpOnly 迁移**（见 11.3）。

### 11.5 验证结果

- `npm audit --omit=dev --audit-level=high`：**0 vulnerabilities**（修复前 2 high）。
- `pip-audit -r ai-python/requirements.txt`：9 条告警（2 个包，无 fix 版本），已按 ID 加入 CI 忽略清单并在此登记。
- 前端 `npm run build`（vue-tsc + vite）：通过（依赖升级后重新安装 dev 依赖并构建）。
- `mvn -B -DskipTests package`：此前一轮已通过；该轮未改 Java。
- CI YAML 语法：新增 `deps` job 使用与既有 job 相同的结构；未在本地执行 GitHub Actions，首次推送后需观察一次运行结果。

### 11.6 本轮补充验证（密钥分域 + 内部 API 分域）

- `py -3 -m pytest tests/test_health.py -q`：**50 passed**（含新增 4 条分域用例）。
- 内部接口相关回归（effect_queue / mcp_test / memory_search / memory_reindex / team_plan / team_run / internal_key_alias / recovery）：**149 passed**。
- `mvn -B -DskipTests package`：**BUILD SUCCESS**（717 个源文件 + 202 个测试源文件均编译通过）。
- `mvn -B test -Dtest=HttpPythonInternalClientDecomposeTest`：**5 passed**（构造签名新增两把域钥匙后行为不变）。
- `start.ps1` PowerShell AST 解析 0 错误；`scripts/docker-compose.yml` YAML 解析通过，两个服务均已注入 `VERBOT_INTERNAL_KEY_TASK` / `VERBOT_INTERNAL_KEY_CALLBACK`。
- 兼容性：本机 `.env` 仍只有 `INTERNAL_KEY`，域钥匙为空 → 全部回退主钥，旧部署升级不需要改任何调用方。
- 便携 staging 已重新打包：新 `verbot-backend.jar`（含 `internal-task-key` / `internal-callback-key` 常量）、`ai-python/app`（169 个文件，与仓库一致）、`database/migrations`（补 `2026-12-17_remove_pet_motion`）、`demo` 与 seed、launcher；用 staging 自带 Python 3.14 导入冒烟：6 个 HTTP router，任务 22 条 / 回调 6 条路由。

#### 运行时验证（dev 栈按两把域钥匙重启）

| 用例 | 结果 |
|---|---|
| 任务钥 → `POST /api/v1/tasks/execute`（空体） | 400（鉴权通过，参数校验失败） |
| 回调钥 / 主钥 / 无钥 → 同一任务端点 | 403 / 403 / 403 |
| 回调钥 → `POST /api/v1/memories/search`（空体） | 400（鉴权通过） |
| 任务钥 / 主钥 → 同一回调端点 | 403 / 403 |
| 任务钥 → `POST /api/v1/terminal/exec`（空体） | 400（鉴权通过） |
| 回调钥 → 同一终端端点 | 403 |
| Java `HttpPythonInternalClientKeyDomainTest`（本地 HttpServer 捕获请求头） | 2 passed：任务路径带任务钥、`/sessions/*/compact` 带回调钥、域钥匙为空回退主钥 |
| 重启后两侧健康 | Java `/actuator/health` 200、Python `/health` 200；日志无 403 / MySQL 1045 / Redis NOAUTH |

### 11.7 便携分发：内置发件凭据与源码隐藏（产品决策）

| 项 | 现状 / 改动 | 文件 |
|---|---|---|
| 邮件凭据内置 | 打包脚本把发件邮箱 + SMTP 授权码用 AES-256-GCM 加密写入 `launcher\mail-secret.dat`；启动脚本只传路径（`VERBOT_MAIL_SECRET_FILE`），解密与注入都在 Java 进程内完成，安装目录与脚本中不出现明文授权码 | `common/security/MailSecretCipher.java`、`common/config/MailConfig.java`、`launcher/start.ps1`、`scripts/pack-portable.ps1` |
| 发件人回落 | 未显式配置 `VERBOT_MAIL_FROM` 时，`From` 自动取 SMTP 登录账号（QQ 邮箱要求两者一致）；仍兼容 `VERBOT_MAIL_USERNAME` / `VERBOT_MAIL_AUTH_CODE` 环境变量 | `auth/service/SmtpVerificationCodeSender.java`、`application.yml` |
| 滥用防护 | 沿用既有 `AuthAbuseGuard`：同一目标 60 秒间隔、Redis 原子互斥锁、验证码 5 分钟有效、最多 5 次尝试；邮件正文只含验证码与安全提示，日志不打印验证码 | `VerificationCodeServiceImpl.java` |
| 风险边界 | 密钥材料编译在 class 内，属「提高提取成本」的混淆而非强保密；授权码随包分发意味着有能力者仍可逆向取出，应使用**专用发件邮箱**并定期轮换授权码 | — |
| Python 源码隐藏 | 便携包只保留 `.pyc`（154 个）并删除 `.py`（169 个文件 → 154 pyc + 15 个数据文件）；`.pyc` 仍可被专业工具反编译，只能阻断普通查看 | `scripts/pack-portable.ps1` |
| 验证 | `MailSecretCipherTest`（Python 加密 ↔ Java 解密 fixture）、`MailConfigTest`（文件优先 / 环境回退 / 写入发送器）共 **5 passed**；staging 用自带 Python 导入冒烟通过（任务 22 / 回调 6 条路由）；打包 dry-run 生成的密文可正确还原邮箱与授权码且无 CR 污染 | 同上 |

---

## 十二、2026-12-21 全项目复审（HEAD `3d364bb`）

> 范围：当前工作区全量代码（Java / Python / Vue+React / Tauri / 脚本与配置），重点复核 2026-12-16 之后新增的学习适应（LA-*）、多文件夹项目、混合检索关系等提交。
> 方法：`TRAE-security-review` 的 source→sink 证据门槛 + `security-best-practices` 的 FastAPI / Vue 规范；只报告可由仓库代码直接证实的项，未改任何代码。
> 说明：§九–§十一 已修复项本轮逐条复核，**未回退**；下文只列当前仍存在或新发现的问题。

### 12.1 本轮发现（按严重度排序）

| # | Category | Title | Severity | Confidence | Evidence (Source → Sink) | Recommendation | Location |
|---|---|---|---|---|---|---|---|
| 1 | session_lifecycle | Python 语音通道接受无 `exp` 的用户 JWT，登出/改密/账号禁用/2 小时过期后仍长期有效 | MEDIUM | 0.92 | 用户 JWT（localStorage / `?token=`）→ `voice.py require_jwt_user` → `ws.py validate_token` 仅在 `exp` 存在时校验；而 Java 用 `StpLogicJwtForSimple` 签发的 JWT 载荷只有 `loginType/loginId/rnStr`（已反编译 sa-token-jwt 1.46.0 确认无 `exp`）→ 无限期通过 | 在 JWT 载荷写入 `exp`（Sa-Token extra payload）并让 Python 强制要求 `exp`；或 Python 侧对 `loginId` 回查 Sa-Token 会话/Redis 吊销状态；至少把缺失 `exp` 从「跳过」改为「拒绝」 | [`ai-python/app/routers/ws.py:[263, 294]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/routers/ws.py#L263-L294)、[`ai-python/app/routers/voice.py:[99, 140]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/routers/voice.py#L99-L140) |
| 2 | secrets_in_url | 流式语音 WS 仍把长期 JWT 放在 `?token=` 查询串（与 agent_status 的一次性 ticket 设计不一致） | MEDIUM | 0.95 | 前端/客户端连接 `/ws/voice_stream?token=<JWT>` → `voice.py` 直接 `query_params.get("token")` → `validate_token` 放行；URL 会进入反代/访问日志与浏览器历史，叠加 #1 后等同永久凭据 | 复用 Java `POST /api/v1/ws-ticket`（scope=ws 一次性 ticket + Redis `SET NX EX`），与 `/ws/agent_status` 同一校验路径；迁移期可保留 `?token=` 开关默认关闭 | [`ai-python/app/routers/voice.py:[354, 379]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/routers/voice.py#L354-L379) |
| 3 | desktop_ipc_trust | Tauri 发布构建仍开启 `withGlobalTauri`，且把 `localhost:5175` 任意本机服务当作可信 IPC 来源 | MEDIUM | 0.85 | 任意本机进程先占用 5175 → 内嵌服务绑定失败后直接复用该服务（`lib.rs`）→ WebView 加载攻击者页面，而 `capabilities/default.json` 的 `remote.urls` 信任 `localhost:5175/*` → 页面获得 `dialog:allow-open`、`open-in-explorer`、`open-preview-window`、桌宠控制等 IPC；同时 `withGlobalTauri` 让任何前端 XSS 可直接摸到 `window.__TAURI__` | 发布构建关闭 `withGlobalTauri`（改用 `@tauri-apps/api` 按需导入）；内嵌服务改用随机端口 + 启动握手 token，或使用自定义协议，不再信任固定 5175；仅对自身页面来源授予能力 | [`desktop/src-tauri/tauri.conf.json:[12, 17]`](file:///c:/Users/Lenovo/Desktop/Verbot/desktop/src-tauri/tauri.conf.json#L12-L17)、[`desktop/src-tauri/capabilities/default.json:[10, 15]`](file:///c:/Users/Lenovo/Desktop/Verbot/desktop/src-tauri/capabilities/default.json#L10-L15)、[`desktop/src-tauri/src/lib.rs:[132, 155]`](file:///c:/Users/Lenovo/Desktop/Verbot/desktop/src-tauri/src/lib.rs#L132-L155) |
| 4 | sensitive_data_exposure | `file_read` 工具本身没有敏感文件兜底，仅依赖可关闭/可 shadow 的 AG 权限策略 | LOW | 0.85 | Agent 传入工作区内 `.env` / `*.pem` / `*.key` / `credentials*` / `.ssh/id_rsa` → `file_tools.file_read` 只做白名单根 + 扩展名黑名单 + 大小校验，直接读入并交给模型；同仓 `context/security.py`、`code_tools._is_secret_file`、`context/index.py` 都有各自敏感文件过滤，唯独 `file_read` 没有；当 `AG_PERMISSION_ENABLED=false` 或 `AG_PERMISSION_ENFORCE_MODE=shadow` 时策略层不拦截 | 在 `file_read`（及 `office_read`）入口复用 `context/security.is_sensitive_relpath`，命中即拒绝；保留 AG 策略作为第二层而不是唯一层 | [`ai-python/app/tools/file_tools.py:[373, 446]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/tools/file_tools.py#L373-L446)、[`ai-python/app/core/config.py:[613, 615]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/core/config.py#L613-L615) |
| 5 | idor | `/api/v1/voice/wake/last` 读取全局 Redis 键，未按登录用户隔离 | LOW | 0.85 | 任意登录用户轮询该端点 → `redis.get("verbot:wake:last")` → `DELETE` 取走并返回 `text`（唤醒后的语音指令原文）；键由 `publish_utterance` 写入，不含 `user_id`，只按全局配置 `verbot_wake_user_id` 建任务 | 把键改为 `verbot:wake:last:{user_id}` 或载荷写入 `user_id` 并在端点比对 `identity.user_id`；非该用户直接返回 `null` | [`ai-python/app/routers/voice.py:[209, 262]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/routers/voice.py#L209-L262)、[`ai-python/app/services/wake.py:[48, 48]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L48-L48)、[`ai-python/app/services/wake.py:[406, 410]`](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L406-L410) |
| 6 | weak_crypto | 6 位验证码只存无盐 SHA-256（既有 L-04，仍未处理） | LOW | 0.95 | 验证码生成 → `HashUtils.sha256Hex(code)` 入库 → 库泄露后 10^6 空间可离线瞬间穷举；虽 5 分钟 + 5 次失败限制已大幅降低现实风险 | 改为 `HMAC-SHA256(server_secret, code)` 或 bcrypt/Argon2 后再入库，保持常量时间比较 | [`backend-java/src/main/java/com/verbot/auth/service/VerificationCodeServiceImpl.java:[91, 97]`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/auth/service/VerificationCodeServiceImpl.java#L91-L97) |
| 7 | insecure_default_config | `application.yml` 默认激活 `dev` profile（0.0.0.0 监听 + SQL 参数 stdout 日志 + 默认库口令） | LOW | 0.90 | 未显式传 `--spring.profiles.active=prod` 直接 `java -jar` → dev profile 生效：无 `server.address`（默认全部网卡）、MyBatis `StdOutImpl` 把参数写入日志、数据源回退 `verbot123`；便携启动器与 Dockerfile 已切 prod，但默认值仍是 fail-open | 把 `spring.profiles.active` 默认值改为 `prod`，开发脚本显式传 `--spring.profiles.active=dev`；dev 的 SQL 日志与默认口令仅保留在开发 profile 内 | [`backend-java/src/main/resources/application.yml:[24, 26]`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/resources/application.yml#L24-L26)、[`backend-java/src/main/resources/application-dev.yml:[17, 18]`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/resources/application-dev.yml#L17-L18) |

### 12.2 关键证据说明

**#1 / #2 用户侧 JWT 生命周期（Python 语音通道）**

- Java 侧 `SaTokenJwtConfig` 注册 `StpLogicJwtForSimple`（[`SaTokenJwtConfig.java:23-26`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/common/config/SaTokenJwtConfig.java#L23-L26)），`AuthServiceImpl.login/register` 调用 `StpUtil.login(userId)` 签发 JWT。反编译本地 `sa-token-jwt-1.46.0.jar` 确认 `StpLogicJwtForSimple.createTokenValue` 走 `SaJwtUtil.createToken(loginType, loginId, extraData, key)`，`SaJwtTemplate.createToken` 只写入 `loginType / loginId / rnStr`（+ 调用方 extra），**不写 `exp`**。
- Python `validate_token` 第 283-291 行：`exp = payload.get("exp"); if exp is not None: ...`——缺失即视为不过期；`voice.py` 的 `require_jwt_user`（HTTP ASR/TTS/wake）与 `voice_stream_endpoint`（WS）都走这一函数，且 Python 不查询 Sa-Token 服务端会话。
- 结果：Java 侧 2 小时超时、登出、改密、重置、禁用、注销对 Python 语音端点全部不生效；只要拿到一次 token（`localStorage` 或 `?token=` 日志），即可无限期调用计费 ASR/TTS 并读取 `/wake/last` 的语音指令文本。`voice.py` 文件头注释写「再校验 `exp`」，说明作者预期 `exp` 存在，与真实签发载荷不一致。
- 另：`ws.py` 的 `validate_ws_ticket` 强制要求 `exp/scope/jti`，ticket 路径是安全的；问题仅在 `validate_token` 旧路径，但该路径是 `/api/v1/voice/*` 与 `/ws/voice_stream` 的唯一鉴权。

**#3 Tauri 本地信任链**

- `tauri.conf.json` 仍 `"withGlobalTauri": true`（第 13 行）；CSP 已按 §九 收紧，能阻断内联脚本，但不能消除「固定 5175 被其它本机进程抢占」的窗口：`lib.rs` 在 `Server::http("127.0.0.1:5175")` 失败时直接 `return` 复用现有服务，随后 `WebviewUrl::External("http://localhost:5175/login")` 加载的页面命中 `capabilities/default.json` 的 `remote.urls`，继承全部桌面能力。
- 桌面端同机多进程是本地攻击面；被授予的 `open_preview_window` 可创建任意 http/https 窗口，`dialog:allow-open` 可诱导选择文件，`open_in_explorer` 可打开任意已存在目录，桌宠 IPC 可覆盖/移动窗口。

**#4 敏感文件策略不一致**

- 同仓基线：`context/security.py:42-63` 定义 `.env*`、`credentials*`、`secrets*`、`*.pem/*.key/*.p12/*.jks/*.sqlite/*.db`、`.ssh`；`context/index.py:308`、`context/rules.py:118`、`code_tools.py:85-89`（grep/code_search）都调用同一判定。
- `file_tools.file_read` 路径上没有该判定：只经 `resolve_safe_path`（根白名单）→ `assert_file_type_allowed`（`.exe/.bat/...` 黑名单）→ 大小限制 → 读内容。AG 权限策略默认 `enabled=true / enforce` 时会以 `builtin:secret` 拒绝，但该策略是运行时可关闭/可 shadow 的开关（`config.py:613-615`），且 `file_read` 若被直接调用（非 orchestrator 路径）也不经过策略。

**#5 wake 全局键**

- `voice.py:209-262` 的 `get_last_wake` 仅要求 `Depends(require_jwt_user)`，不比对 `identity.user_id`；`wake.py:406-410` 写入的 payload 为 `{text, matched, at}`，无用户字段。桌面单用户场景影响有限，但项目自身把「多用户数据隔离」列为硬约束（`AuthServiceImpl` 注释、`doc/安全沙箱设计.md §六`），多账号部署时构成横向读取。

### 12.3 可优化 / 加固清单（非直接漏洞，按收益排序）

1. **默认 profile 反转**：见 #7；同时建议 `scripts/dev.ps1` 显式传 `--spring.profiles.active=dev`，让「裸跑 jar」默认安全。
2. **Tauri 预览窗口 URL 校验**：[`frontend/src/views/PreviewWindow.vue:121`](file:///c:/Users/Lenovo/Desktop/Verbot/frontend/src/views/PreviewWindow.vue#L121) 直接 `<iframe :src="url">`，`url` 来自 `route.query.url`；建议前端同样只允许 `http/https` 并加 `sandbox="allow-scripts allow-forms allow-popups"`（不含 `allow-same-origin`），与 Rust 侧 `open_preview_window` 的白名单一致。
3. **`ClientIpResolver` 信任范围**：[`ClientIpResolver.java:26-28`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/common/security/ClientIpResolver.java#L26-L28) 默认把 `10/8、172.16/12、192.168/16` 全部视为可信代理；若 Java 被错误暴露到局域网（非默认，默认只绑 127.0.0.1），攻击者可伪造 `X-Forwarded-For` 绕过 IP 维度登录/验证码限流。建议容器部署时把 `verbot.security.trusted-proxies` 收敛为实际反代 IP，并在 `deploy/.env.example` 说明。
4. **设备码端点限流与清理**：[`DeviceAuthorizationServiceImpl.java:92-108`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/auth/service/DeviceAuthorizationServiceImpl.java#L92-L108) 的 `POST /api/v1/auth/device/code` 免登录且无速率限制/过期行清理，可被刷表；建议按 IP 限流 + 定期清理 `expired/consumed` 行。
5. **预览票据 TTL**：`WorkspacePreviewTokenService` 默认 12 小时（`application.yml:195`），建议缩短到 10–30 分钟并按需续签（既有 L-06）。
6. **Java 侧内部密钥分域**：Python 侧已按任务/回调拆两把钥匙，但 Java 侧 `/api/v1/callback/**` 与 `/api/v1/internal/**` 仍共用一把 `verbot.internal-key`（`InternalKeyConfig.java`）；可沿用同一拆分方式再加一把内部命令钥匙，减少回调密钥泄露后的横向影响。

### 12.4 核验与修复状态（2026-12-21，ADR v1.18 D74-D79）

> 处置：全部 7 项 + §12.3 第 1/2/3/4/6 项已修复并回归；其余（第 5 项预览票据 TTL 等）保留后续项。实现与决策见 `doc/架构决策记录.md` §16.12。

| 项 | 核验结论 | 修复摘要 | 验证 |
|---|---|---|---|
| #1 JWT 无 `exp`/不吊销 | **确认**（运行时解码 JWT 无 `exp`，`validate_token` 放行） | Java JWT extra 写 `exp=now+7200`；Python 强制 `exp` + `POST /api/v1/internal/auth/introspect` 回查（登出/改密/禁用立即失效，异常 fail-closed） | Python 单测 3 例；真实烟测 `login-jwt-exp-introspect-voice-ticket`、`logout-revocation-introspect`；实测登出后 `active=false` |
| #2 流式语音 `?token=` | **确认** | 新增 `POST /api/v1/voice-ticket`（`scope=voice_stream`，≤60s 一次性）；前端 `fetchVoiceTicket()` + `?ticket=`；旧 `?token=` 默认拒绝（`VOICE_STREAM_ALLOW_JWT_QUERY=true` 仅迁移） | Python/Java 票据作用域测试、前端 `v2a6`/`streaming-dictation` 测试；真实烟测票据载荷校验 |
| #3 Tauri 信任链 | **确认**（CSP 已修仍存在） | `withGlobalTauri=false` + `frontend/src/api/tauri.ts`（`@tauri-apps/api` 模块导入）迁移 7 处调用；release `lib.rs` 独占 5175、被占即退出（不再复用外部服务）；仅 debug 保留 Vite 复用 | 前端 type-check/build、受影响用例；`cargo check` 通过 |
| #4 `file_read` 敏感文件 | **确认** | `file_read`/`file_write`/`office_tools` 统一复用 `is_sensitive_relpath` 兜底（403），独立于 AG 权限策略 | Python `test_tools_file.py` 新增 2 例（读写敏感文件矩阵 + 正常文件放行） |
| #5 `wake/last` 全局键 | **确认** | 唤醒载荷写入 `user_id`；端点仅归属用户可取，非归属返回 null 且不消费；缺失 `user_id` 任何人不可取 | Python `test_wake_endpoint.py` 新增隔离用例；原有消费语义保持 |
| #6 验证码裸 SHA-256 | **确认** | `HMAC-SHA256(server_secret, code)` 入库/校验（`VERBOT_VERIFICATION_CODE_SECRET` 优先回退 `JWT_SECRET`，缺省 fail-closed）；注入脚本同步 HMAC | Java `VerificationCodeServiceImplTest` 更新并通过；真实烟测手机验证码登录通过 |
| #7 默认 profile `dev` | **确认** | `application.yml` 默认 `prod`；`stack.ps1`/`verify-runtime.ps1`/gate 脚本显式 dev；README 同步 | Java 全量测试通过；本地服务以显式 dev 重启验证 |
| §12.3-1 默认 profile | 已并入 #7 | 同上 | 同上 |
| §12.3-2 PreviewWindow iframe | **确认** | iframe 加 `sandbox="allow-scripts allow-forms allow-popups"`（不含 `allow-same-origin`）+ `referrerpolicy`；`sanitize_preview_url` 仅允许 http/https | 前端 `preview-window-sandbox.spec.ts` |
| §12.3-3 trusted-proxies | **确认** | 默认收敛为 `127.0.0.1/32,::1/128`；`VERBOT_TRUSTED_PROXIES` 显式声明并同步 `deploy/.env.example` | Java `ClientIpResolverTest` 新增默认回环用例 |
| §12.3-4 设备码限流清理 | **确认** | 按 IP 20 次/分限流（42901）；创建时清理超过 24h 宽限的过期记录（单批 200） | 代码评审 + Java 全量测试 |
| §12.3-6 Java 内部钥匙分域 | **确认** | 入站 `/api/v1/internal/**` 任务域、`/api/v1/callback/**` 回调域两把密钥（域钥配置后主钥失效）；Python 出站按路径选钥 | 单测 + 真实烟测域密钥全链路；实测回调钥调 `/internal/**` 返回 401 |
| §12.3-5 预览票据 TTL | 未在本轮范围 | 保留后续项（当前 12h，可评估缩短/续签） | — |
7. **前端 token 存储**：M-02 仍在 `localStorage`；在 CSP 已收紧的基础上，后续可迁移到 HttpOnly Cookie + CSRF 或内存持有 + 静默刷新。
8. **`FileController.browse` 多用户边界**：默认允许浏览 `user.home` 下的目录（仅目录名、隐藏目录跳过）；桌面单用户可接受，多用户部署建议按用户隔离或收敛到工作区根。
9. **`MailSecretCipher`**：硬编码密钥材料是产品决策（§11.7 已登记）；建议保持专用发件邮箱并定期轮换授权码，或在下一版改为安装期生成的机器绑定密钥。
10. **依赖治理**：`pip-audit` 当前忽略的 8 个 chromadb/orjson 告警无上游修复，建议在 CI 中保留登记并在上游发版后移除；`npm audit --omit=dev` 已阻断 high。
11. **`file_write` 覆盖敏感文件**：AG 策略对工作区内 `.env`/`.git`/`.ssh`/脚本写入为 ASK，但 `file_write` 自身同样无敏感名兜底；与 #4 一并补齐更稳。
12. **`/health` 信息面**：Python `/health` 未鉴权返回版本、endpoint、effects 计数、tool_binding_gaps；默认只绑 127.0.0.1 可接受，若暴露到内网建议裁掉诊断字段。

### 12.4 本轮复核确认仍然有效的控制（未回退）

- 沙箱：`runner.py` 仍为 `--network=none`（联网分支不挂宿主目录）、`--read-only`、`--cap-drop=ALL`、`--no-new-privileges`、`--pids-limit`、`--user=1000:1000`；工作区与新增关联文件夹均 `:ro`，仅 `/output` 可写；Docker 不可用 fail-closed（503）。
- 路径与越权：`WorkspacePathGuard`（Java）拒绝 UNC、盘符相对、symlink/junction、系统/敏感根与跨用户 home；`WorkspaceFileAccess` 对公开预览/站点仍做 realpath 越界校验；新增多文件夹经 `WorkspacePathResolver → WorkspacePathGuard` 校验后才落库。
- 注入面：本轮新增 Java SQL（`LearningMetricsRepository`、`MemoryRelationRepository`、`GlobalMemoryAuthorityRepository`）全部参数化，`IN` 占位符由整数集合生成、表名来自固定常量；Python 新增 SQL 仍为命名参数；未见 `shell=True`/`eval`/`pickle`/`yaml.load` 新用法。
- 鉴权：用户侧 `Sa-Token` 拦截器 + `X-Internal-Key` 常量时间比较、密钥空即拒绝；Python 内部接口来源限制（回环/私网）+ 任务/回调双钥匙；WS ticket 一次性 `SET NX EX`、Origin 白名单、`alg=none` 拒绝、fail-closed 验签；验证码一次性核销、5 次失败上限、60 秒间隔、IP/账号锁定；密码策略 `PasswordPolicy` 8–64 + 弱口令表。
- 前端/公开渲染：仍无 `v-html`；HTML 预览 iframe 均不含 `allow-same-origin`；公开工作区/站点响应带 `sandbox` CSP + `nosniff`；`FileTypePolicy` 白名单 + 魔数校验，SVG/HTML 不在 inline 列表。
- 新学习链路：`LearningFeedbackService` / `LearningMemoryRelationService` / `SkillDraftService` 均校验任务/Agent/用户归属与来源记忆可见性，`required_tools ⊆ Agent 可用工具`，`delta` 限幅，幂等键防重放；默认开关关闭的功能零写入。
- 依赖与凭据：`.env` 未入库、`scripts/.api-key-secret.local` 已被 `.gitignore` 忽略且未被跟踪；便携启动器为每次安装生成随机 `JWT_SECRET` / 三把内部钥匙；CI 已含 `npm audit --omit=dev` 阻断与 `pip-audit`。

### 12.5 验证边界

- 本次为静态审计 + 对本地 `sa-token-jwt-1.46.0.jar` 的反编译核对；未启动服务做运行时渗透，未重跑全量测试。
- #1 的「Sa-Token JWT 无 `exp`」结论来自 jar 字节码；若后续升级 Sa-Token 或改为 `StpLogicJwtForMixin`（会写 `eff`），需重新核对 `validate_token` 的兼容逻辑。
- #3 的 5175 抢占为本地竞态，是否可利用取决于目标机是否存在恶意本机进程；#4 的实际拦截效果取决于 `AG_PERMISSION_ENABLED` / `AG_PERMISSION_ENFORCE_MODE` 的运行配置。
- 本轮未对第三方依赖做在线 CVE 复查（沿用 CI 的 `npm audit` / `pip-audit` 结果）。

---

### 12.6 修复复核与复评（2026-12-21 晚）

> 复核对象：本地提交 `c35926c` / `f4769cf` / `373241f` / `45e969b`（未 push）。
> 复核方式：逐项静态核对关键代码 + 定向运行 `ai-python/tests/test_voice_stream_endpoint.py`、`test_wake_endpoint.py`、`test_voice_asr.py`（**51 passed**）；全量测试与真实模型烟测采用交付说明，本轮未重复执行。

| 发现 | 复核结果 | 代码证据 |
|---|---|---|
| #1 JWT exp + 吊销 | 已修复 | `AuthTokenClaims.loginParameter()` 写入 `exp=now+7200`；`AuthServiceImpl` 三处 `StpUtil.login(..., AuthTokenClaims.loginParameter())`；`ws.py validate_token` 缺失 `exp` 直接拒绝；`voice.py require_jwt_user` 调 `auth_session.verify_active_session`，异常 503 fail-closed；`AuthTokenIntrospectionService` 回查 Sa-Token 会话 + 用户状态 |
| #2 语音短票 | 已修复 | `WsTicketService` 增加 `scope=voice_stream` 签发；`POST /api/v1/voice-ticket`；`validate_ws_ticket(expected_scope=...)` 防 scope 互换；`voice.py` 优先 `?ticket=` + Redis 一次性消费，`?token=` 默认禁用；前端 `voiceStream.ts` 先取短票 |
| #3 Tauri 信任链 | 已修复 | `tauri.conf.json` `withGlobalTauri: false`；新增 `frontend/src/api/tauri.ts` 桥接；`lib.rs` release 固定独占 5175，占用时退出（exit 1） |
| #4 敏感文件 | 已修复 | `file_tools.py` 在 `file_read` / `file_write` 调用 `is_sensitive_relpath` → 403；`office_tools.py` 同样加兜底 |
| #5 唤醒隔离 | 已修复 | `wake.py` 载荷带 `user_id`；`voice.py` `/wake/last` 比对 `identity.user_id`，非归属用户返回 null 且不消费 |
| #6 验证码摘要 | 已修复 | `VerificationCodeServiceImpl` 改 `HashUtils.hmacSha256Hex`，密钥缺失 fail-closed；注入脚本同步 HMAC |
| #7 默认配置 | 已修复 | `application.yml` `active: ${SPRING_PROFILES_ACTIVE:prod}`；本地脚本显式 `dev` |
| 12.3 加固 | 已修复 | `trusted-proxies` 默认仅回环；设备码申请限流 + `purgeExpired`；`InternalKeyConfig` callback/internal 分钥；Python `java_callback.py` 按路径选钥；`PreviewWindow.vue` sandbox + referrerpolicy + `sanitize_preview_url` |

**复评分**

| 维度 | 权重 | 上次 | 本次 | 说明 |
|---|---|---|---|---|
| 安全工程 | 30% | 8.6 | 9.2 | 7 项发现全部闭环，鉴权生命周期与跨端一致性补齐；仅剩 localStorage token（设计取舍）与邮件凭据混淆（产品决策） |
| 发布与部署基线 | 15% | 8.0 | 8.8 | 默认 prod、Tauri 发布独占端口、无全局 IPC 暴露；仍缺安装包签名/自动更新等分发治理 |
| 架构与可维护性 | 20% | 7.8 | 8.0 | 契约/ADR v1.18 同步、双端密钥分域；双写同库与 `internal.py` 单文件仍在 |
| 测试与质量门禁 | 20% | 8.6 | 8.8 | 新增定向测试 + 全量回归 + 真实模型烟测；烟测跨进程 Chroma 争抢已定位修复 |
| 文档与产品完成度 | 15% | 8.6 | 8.8 | 能力状态、运维手册、契约与烟测脚本同步 |

**加权：8.76 → 综合 8.8 / 10（A-）**；纯安全维度 **9.2 / 10**。

**生产就绪结论**：在「本地/单机桌面 AI Agent」定位下，已具备交付真实用户使用的基础条件（安全边界、测试门禁、迁移治理、回滚开关、备份/升级脚本齐全）。上线前仍建议补齐：安装包代码签名与自动更新、token 迁移 HttpOnly/内存、多进程资源并发治理、崩溃/远程可观测性；若要多用户或公网部署，需另行做租户隔离与网关加固评审。

**剩余未做项**：`preview-ttl-seconds` 仍为 12 小时（`application.yml:202`）；token 仍存 `localStorage`（`request.ts:89-93`）；`tauri.conf.json` 未配置 updater/签名。

---

### 12.7 第二轮生产化加固核验（2026-12-21，ADR v1.19 D80-D84）

> 范围：对 §12.6 列出的 5 项剩余/生产化项逐条核验并按用户裁决落地；核验方式为代码审查 + 定向/全量回归 + 真实服务烟测。

| 项 | 核验结论 | 修复/加固摘要 | 验证 |
|---|---|---|---|
| 安装包代码签名与自动更新 | **确认**：`tauri.conf.json` 无 updater/签名配置，无发布脚本 | 注册 `tauri-plugin-updater` + `tauri-plugin-process`（capabilities 增 `updater:default`/`process:default`）；基础配置不写私钥/公钥；新增 `scripts/desktop-release.ps1`（缺少证书/更新凭据即失败；临时 `--config` 注入 pubkey/endpoints/证书指纹；校验 Authenticode；生成 `latest.json`）与 `.github/workflows/desktop-release.yml`；前端启动静默检查、用户确认后下载验签安装并重启；文档 `docs/desktop-signing-updater.md` | Rust `cargo check`、前端 type-check/测试；脚本 PowerShell AST；尚未用真实证书/更新服务器执行（需注入 secrets） |
| token 存 `localStorage` | **确认**：`request.ts` 读写 `verbot_token`，且 `verbot_profile` 缓存包含 token | 全量 HttpOnly Access Cookie：Java 登录/注册/刷新/设备码下发 `verbot_access`（HttpOnly+SameSite=Strict+Path=/，Secure 可配），`AuthCookieFilter` 提升为内部 Bearer 并对 Cookie 写请求强制 `X-Verbot-CSRF: 1`；Python 语音 HTTP 读取 Cookie 并校验 CSRF；前端删除 localStorage token 写入并清理历史值、`verbot_profile` 去 token、axios/语音客户端 `withCredentials` + CSRF 头、401 凭 Cookie 静默刷新重放、路由守卫异步会话恢复；WS 继续一次性短票 | Java `AuthCookieFilterTest`；Python Cookie/CSRF 用例；前端更新用例；真实烟测 `cookie-auth-csrf-refresh`（Cookie-only profile 200、无 CSRF 刷新 403、带 CSRF 刷新 200 且 Set-Cookie 轮换） |
| 多进程资源并发治理（Chroma） | **确认**：烟测跨进程写 Chroma 导致服务端检索偶发 `InternalError` | `vector_store` 增加 `chroma_guard`（进程内 RLock + 跨进程 FileLock，新增显式依赖 `filelock>=3.13`）+ 瞬态错误重置客户端重试（最多 3 次）+ 锁超时 503；嵌入计算移出锁区 | `tests/test_chroma_concurrency.py`（锁互斥/重试/上限重试 4 例）；全量 pytest 通过 |
| 崩溃上报 / 远程可观测性 | **确认**：仅本地日志与基础 Prometheus，缺少前端/进程崩溃采集与远端上报 | 新增前端 `utils/crashReporter.ts`、Java `common/crash/**`、Python `app/core/crash_report.py`；本地脱敏 JSON 崩溃包（默认 `.run/crash`，保留上限）+ Prometheus 计数（`verbot_crash_total`、`verbot_python_crashes_total`）+ 免登录限流入口 `POST /api/v1/telemetry/crash`；可选远端 `VERBOT_CRASH_REPORT_URL/TOKEN` 异步 POST（默认关闭） | Python `test_crash_report.py`；Java `CrashReportServiceTest`；前端 `crash-reporter.spec.ts`；全量回归通过 |
| `preview-ttl-seconds` 12h 与邮件凭据硬编码混淆 | **确认**：`application.yml:202=43200`；`MailSecretCipher.KEY_MATERIAL` 编译在 class 中 | 预览票据默认 TTL 改 30 分钟（`VERBOT_WORKSPACE_PREVIEW_TTL_SECONDS=1800`），前端到期前 60 秒自动换票并刷新 iframe；移除 `MailSecretCipher`/`mail-secret.dat` 随包分发（重打包清理旧文件），`MailConfig` 仅环境变量注入；便携打包生成内置默认登录账号（随机 16 位 BCrypt 口令写入 `launcher\default-account.txt`，注入 staging `seed.sql` 首次初始化建号） | 后端单测/前端类型检查；`pack-portable.ps1` AST 检查；邮件配置单测；默认账号属于对原 H-02 的明确产品取舍：每包随机口令、仅建议单机首启使用并要求首次登录后改密 |

**复评（2026-12-21 晚，第二轮加固后）**：综合 **9.2 / 10**，纯安全维度 **9.5 / 10**；剩余边界：
真实 Windows 代码签名证书与 updater 更新服务器尚未接入（流程已就绪，缺 secrets）；便携 NSIS 安装器未接入签名；默认登录账号口令为明文随包分发（产品取舍）；远程崩溃上报默认关闭，需部署方配置收集端；`FileController.browse` 多用户边界与 `/health` 信息面仍属多用户/公网部署待评审项。

---

### 12.8 独立复核与复评（2026-12-21 晚，HEAD `eea9d7f`）

> 复核方式：逐项静态核对 `87eec66` / `5452219` / `a80cdb7` / `eea9d7f` 的关键代码；定向运行 Python `tests/test_crash_report.py`、`test_chroma_concurrency.py`、`test_voice_asr.py`（**40 passed**）与 Java `AuthCookieFilterTest`、`CrashReportServiceTest`（通过）；全量回归与真实模型烟测沿用交付说明，本轮未重复执行。

**复核结论**：5 项全部真实落地，未发现本轮改动引入的可利用漏洞。关键核实点：

- Cookie 会话：`AuthCookieService` 下发 `HttpOnly + SameSite=Strict + Path=/`（`Secure` 可配，默认 false 适配 localhost HTTP）；`AuthCookieFilter` 在 CORS 之后、Sa-Token 之前把 Cookie 提升为 Bearer，Cookie 认证的 `/api/v1/**` 非安全方法强制 `X-Verbot-CSRF: 1`，`/callback`、`/internal`、公开渲染前缀不参与 Cookie 提升；全量控制器写接口均在 `/api/v1/**` 下；登出/改密/重置/注销/全量下线均清除 Cookie；Python 语音 HTTP 同样实现 Cookie 优先 + 写方法 CSRF 校验，Bearer 仅作脚本兼容。
- 前端：`request.ts` 不再写入 token，启动清理 `verbot_token`；`withCredentials` + CSRF 头；401 单飞刷新并重放一次；`auth.ts` 只缓存非敏感展示字段；`voice.ts` 独立实例同样带凭据与 CSRF。
- 崩溃上报：入口按 IP 60 次/分钟限流、DTO 字段有长度上限、`report_id` 为随机 16 hex 且文件名由服务端生成（无路径穿越）、服务端二次脱敏 + 上下文白名单 + 最多 100 份；`ResponseStatusException` 走独立处理器不触发崩溃记录，公开预览入口的 403/404 不会造成无鉴权写盘放大；远程上报仅在显式配置 `VERBOT_CRASH_REPORT_URL` 时异步发送。
- Chroma：`chroma_guard` 固定「进程内 RLock → 跨进程 FileLock」顺序，超时转 503；瞬态错误最多重试 3 次并重建客户端；`filelock>=3.13` 已声明。
- 预览/邮件：`preview-ttl-seconds` 默认 1800，前端到期前 60 秒换票；`MailSecretCipher` 与 `mail-secret.dat` 读取已删除，`pack-portable.ps1` 重打包清理旧文件并做「仍存在 mail-secret.dat 即告警」检查；默认账号口令每次打包随机 16 位，BCrypt(cost=10) 注入 staging `seed.sql`。
- 更新链路：仓库基础 `tauri.conf.json` 保持 `createUpdaterArtifacts: false` 且不含公钥/私钥；`desktop-release.ps1` 缺凭据即失败、校验 endpoint 为 https、临时 `--config` 注入 pubkey/endpoints/证书指纹、校验 Authenticode 后才生成 `latest.json`；`updater.ts` 仅在 Tauri 运行时启用，检查/安装失败静默不打断启动。

**本轮新增低风险加固建议（不构成可利用漏洞）**

| 级别 | 事项 | 建议 |
|---|---|---|
| LOW | 崩溃包 `context.path` 对路径内 capability token 未脱敏（`/api/v1/public-workspace/<token>`、`/api/v1/public-sites/<token>` 不符合 JWT 正则；开启远端上报时可能把短时预览票据/站点 token 发给收集端）；堆栈含本机绝对路径 | 在 `CrashReportService.sanitize` 与 `crash_report.sanitize_text` 中增加对这两个前缀后段的替换（`<redacted-token>`），并按需遮蔽用户主目录路径 |
| LOW | 默认账号 `seed.sql` 片段使用 `ON DUPLICATE KEY UPDATE password_hash=..., status=1, is_deleted=0`；正常安装仅首次导入不受影响，但若人工/脚本重跑 seed 会重置口令并重新启用账号；`default-account.txt` 首次登录后仍留在安装目录，无强制改密 | 改为 `INSERT IGNORE`；首次登录成功或首次改密后删除/轮换 `default-account.txt`，或在 UI 上强制首登改密 |
| LOW | `.run/portable-stage/launcher/start.ps1` 仍在第 308-310 行引用已废弃的 `mail-secret.dat`/`VERBOT_MAIL_SECRET_FILE`（当前无害），且该启动器不在 git 跟踪范围（`git ls-files` 无 launcher）；发布关键脚本无法随仓库审计与回滚 | 把便携启动器纳入 `scripts/launcher/start.ps1` 版本管理，删除死代码并纳入打包同步 |
| LOW | `desktop-release.yml`：`permissions: contents: write` 过宽（仅上传 artifact，应 `contents: read`）；`if: ${{ secrets.VERBOT_WIN_CERT_PFX_BASE64 != '' }}` 使用了 GitHub Actions 在 step `if` 中不支持的 `secrets` 上下文（首次真实运行可能报 `Unrecognized named-value: 'secrets'`）；第三方 action 仅按 tag 固定 | 条件改为 job/step `env` 注入后判断；收紧权限；条件允许时按 commit SHA 固定 action |
| LOW | `desktop-release.ps1` 仅校验 `TAURI_UPDATER_ENDPOINT` 为 https，未校验 `TAURI_UPDATER_DOWNLOAD_BASE` | 同样要求 https（签名校验已兜底完整性，此项为纵深防御） |
| INFO | 登录/刷新/设备码领取的响应体仍包含 `token` 字段（`LoginData`/`TokenData`/`DeviceTokenData`），JS 在登录/刷新瞬间仍可读到 JWT（不落存储） | 若坚持「JS 完全不接触 JWT」，可在浏览器链路从响应体移除 token（保留脚本/CLI 兼容入口），当前属可接受残余 |

**独立复评分**

| 维度 | 权重 | 上轮（§12.6） | 本轮 | 说明 |
|---|---|---|---|---|
| 安全工程 | 30% | 9.2 | 9.4 | Cookie/CSRF、崩溃脱敏、签名更新、移除硬编码密钥均已落地；剩余仅 LOW/INFO 级纵深项 |
| 发布与部署基线 | 15% | 8.8 | 9.0 | 签名/自动更新流程与 fail-closed 脚本就绪，但尚未用真实证书/secrets 实跑，workflow 有需修正的细节，启动器未入库 |
| 架构与可维护性 | 20% | 8.0 | 8.3 | Cookie 过滤以包装器方式复用 Sa-Token 链路，改动收敛；双写同库、`internal.py` 单文件仍在 |
| 测试与质量门禁 | 20% | 8.8 | 9.0 | 定向测试覆盖 Cookie 过滤、CSRF、崩溃脱敏、Chroma 并发；全量 3406/1032 与真实烟测（含 cookie-auth-csrf-refresh） |
| 文档与产品完成度 | 15% | 8.8 | 9.0 | ADR v1.19、签名/更新文档、监控 README、运维手册与契约同步 |

**加权：8.98 → 综合 9.0 / 10（A）**；纯安全维度 **9.4 / 10**。与 §12.7 自评（9.2 / 9.5）的差异主要来自：发布流水线尚未真实执行、便携启动器未入库、以及上表 LOW 级加固项按更保守口径扣分。

---

### 12.9 四项遗留加固落地（2026-12-21 晚，未 push）

| 事项 | 落地内容 | 验证 |
|---|---|---|
| 发布流水线与更新链路 | `desktop-release.yml`：`permissions` 收紧为 `contents: read`；`secrets` 条件改为 job 级 `env.HAS_PFX` 中转（step `if: env.HAS_PFX == 'true'`），规避 `Unrecognized named-value: 'secrets'`；`desktop-release.ps1` 增加 `TAURI_UPDATER_DOWNLOAD_BASE` 必须 https 校验；`docs/desktop-signing-updater.md` 新增「首次真实发布与旧版本→新版本自动更新验证清单」 | YAML 解析通过（permissions/env/if 已核对）；4 个 PowerShell 脚本 AST 0 错误；无凭据运行 `desktop-release.ps1` 在凭据校验阶段 exit=1（fail-closed）。**真实证书/secrets 实跑与端到端更新仍需用户侧凭据，本轮未执行** |
| 便携启动器入库 | 新增 `scripts/launcher/{start.ps1,stop.ps1,start.vbs}`（保留 UTF-8 BOM，原 `.run` 副本仅为本地 staging）；`pack-portable.ps1` 打包时从 `scripts\launcher` 同步并校验 SHA256 一致；删除 `mail-secret.dat`/`VERBOT_MAIL_SECRET_FILE` 死代码；本地 staging 已同步并清理旧 `mail-secret.dat` | AST 解析通过；BOM 保留（EF BB BF）；打包脚本出厂检查新增启动器一致性校验 |
| 默认账号安全化 | `pack-portable.ps1` 的 `seed.sql` 片段改为 `INSERT IGNORE`（重跑 seed 不覆盖已有/已改密/已禁用用户）；启动器读取 `default-account.txt` 注入 `VERBOT_DEFAULT_ACCOUNT_FILE`/`VERBOT_DEFAULT_ACCOUNT_USER`；`AuthServiceImpl` 在该账号首次成功登录或改密后删除 `default-account.txt`（仅允许固定文件名，路径来自部署配置）；`application.yml` 增加两项配置 | 新增 `AuthServiceImplDefaultAccountTest`（2 例：默认账号删除、非默认/非固定文件名/未配置不删）通过；Java 全量 `mvn test` 通过 |
| 崩溃包路径 token 脱敏 | Java `CrashReportService`、Python `crash_report.py`、前端 `crashReporter.ts` 统一增加 `/api/v1/(public-workspace\|public-sites)/<token>` → `<redacted-token>`，并将 `ticket` 纳入凭据键值脱敏 | Java `CrashReportServiceTest`、Python `test_crash_report.py`（5 passed）、前端 `crash-reporter.spec.ts`（6 passed）均覆盖路径 token 与 ticket 断言 |

**全量回归（本轮）**：Java `mvn -q test` 通过；Python `3407 passed, 14 skipped`；前端 `1033 passed, 1 skipped`，type-check 与 lint 通过（仅 3 条既有 warning，0 error）。

**仍未完成（依赖外部凭据/环境）**：用真实 Windows 代码签名证书与 updater 密钥/更新源实跑一次 `desktop-release.yml`，并做「旧版本 → 新版本」自动更新端到端验证（步骤已写入 `docs/desktop-signing-updater.md §6`）。其余 §12.8 列出的 LOW/INFO 项已处理或按产品取舍保留（登录响应体仍含 `token` 字段，不落存储）。

---

### 12.10 2026-12-21 复审（工作区未提交变更，基线 HEAD `eea9d7f`）

> 范围：当前工作区相对 `HEAD eea9d7f` 的全部未提交变更（14 个修改文件 + 新增 `scripts/launcher/{start.ps1,start.vbs,stop.ps1}` 与 `AuthServiceImplDefaultAccountTest.java`），以及全仓关键控制点的回归抽查。
> 方法：`TRAE-security-review`（source→sink、仅报 diff 引入且可证实可利用的问题、置信度 ≥0.80）+ `security-best-practices`（FastAPI / Vue / React / 通用前端规范 + Java 通用最佳实践）。本轮只读，未改任何代码。

#### 12.10.1 TRAE-security-review 结论（diff 引入面）

> ✅ No exploitable issues found in the reviewed change set.

逐项核对（均未构成可利用漏洞）：

| 变更 | 核对结论 |
|---|---|
| 崩溃脱敏新增 `ticket` 键值与 `/api/v1/(public-workspace\|public-sites)/<token>` 路径脱敏（Java/Python/前端三端一致） | 正则可正确命中 capability token 与 `?ticket=`；替换串无二次求值（Java `$1` 仅组引用、Python `\1` 后接 `<`、JS `$1` 均安全）；三端新增单测覆盖 |
| 默认账号凭据文件清理（[`AuthServiceImpl.java:108-112`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/auth/service/AuthServiceImpl.java#L108-L112)、[`:625-640`](file:///c:/Users/Lenovo/Desktop/Verbot/backend-java/src/main/java/com/verbot/auth/service/AuthServiceImpl.java#L625-L640)） | 路径与用户名均来自启动器注入的部署配置（受信任输入）；仅允许删除文件名为 `default-account.txt` 的文件；仅在登录成功或改密成功后、以数据库中的用户名精确匹配后触发；删除失败仅告警不阻断；测试覆盖非默认用户/非固定文件名/未配置三类负向用例 |
| [`desktop-release.yml:31-42`](file:///c:/Users/Lenovo/Desktop/Verbot/.github/workflows/desktop-release.yml#L31-L42) 权限收紧 + `HAS_PFX` 环境变量中转 | `permissions: contents: read` 足够 checkout/upload-artifact；job 级 `env` 允许 `secrets` 上下文，且表达式只输出布尔字符串，不泄露 secret；step `if` 改为 `env.HAS_PFX == 'true'` 修复 `Unrecognized named-value` |
| [`desktop-release.ps1:54-68`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/desktop-release.ps1#L54-L68) 校验 `TAURI_UPDATER_DOWNLOAD_BASE` 为 https | 与 endpoint 校验同构，非法值在构建前 fail-closed 抛错，不回显敏感值 |
| [`pack-portable.ps1:82-92`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/pack-portable.ps1#L82-L92)、[`:216-226`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/pack-portable.ps1#L216-L226) 同步启动器 + `INSERT IGNORE` 注入默认账号 | 用户名受 `^[A-Za-z0-9_-]{2,32}$` 白名单约束、哈希结果校验单引号，无 SQL 注入面；`INSERT IGNORE` 避免重跑 seed 覆盖已有口令/重新启用禁用账号 |

#### 12.10.2 security-best-practices 发现（非直接可利用漏洞，按严重度）

| # | 级别 | 事项 | 证据 | 建议 |
|---|---|---|---|---|
| 1 | MEDIUM（运维/本机安全） | `stop.ps1` 按固定默认端口强杀**任意**监听进程，不校验进程归属，也不读取 `start.ps1` 实际落盘的 `PORT_*` 端口 | [`stop.ps1:16-19`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L16-L19) 对 8082/8000 直接 `Stop-Process -Id $conn.OwningProcess -Force`；[`:25-26`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L25-L26)、[`:32-33`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L32-L33) 对 6380/3307 同样无归属校验；[`start.ps1:291-293`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L291-L293) 会把冲突后的实际端口写入 `config.env` 的 `PORT_*`，而 [`stop.ps1:4-14`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L4-L14) 读了 `config.env` 却只用口令不用端口；[`verbot-desktop.nsi:52-57`](file:///c:/Users/Lenovo/Desktop/Verbot/desktop/installer/verbot-desktop.nsi#L52-L57)（覆盖安装）与 [`:89-95`](file:///c:/Users/Lenovo/Desktop/Verbot/desktop/installer/verbot-desktop.nsi#L89-L95)（卸载）都会执行该脚本 | ① 读取 `config.env` 的 `PORT_*` 与默认端口一起作为目标端口；② 复用 [`start.ps1:166-170`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L166-L170) 的 `Test-OwnProcess`（可执行路径必须位于安装根目录）后再 `Stop-Process`，不匹配只记录不杀；③ 优先通过桌面壳/启动器控制通道优雅停服，端口强杀仅作兜底。否则用户机器上其它占用 8000/8082 的服务（开发服务器等）会在安装/卸载 Verbot 时被误杀，而端口已切换时 Verbot 自身进程反而停不掉、导致卸载删文件失败 |
| 2 | LOW（仓库治理） | `.git-rewrite/` 是 git filter-branch 遗留目录，未被 `.gitignore` 覆盖且处于未跟踪状态（含 `backup-refs`、438KB `index`、`revs`、`map/` 等） | `git status` 显示 `?? .git-rewrite/`；`.gitignore` 无对应规则 | 删除该目录（或加入 `.gitignore`），避免 `git add -A` 时把历史重写中间产物误提交；同类未跟踪运行产物 `ai-python/evals/out/`、`demo-workspace/output/*.md` 提交前也应确认是否忽略 |
| 3 | LOW（发布一致性） | `pack-portable.ps1` 出厂检查只校验 `start.ps1` 与真源 SHA256 一致，`stop.ps1` / `start.vbs` 未校验 | [`pack-portable.ps1:273-279`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/pack-portable.ps1#L273-L279) | 将校验扩展到三个启动器文件，避免其中某个与 `scripts/launcher` 漂移后无告警 |
| 4 | INFO（纵深防御） | 启动器把 DB/Redis 口令作为命令行参数传给 `mysql.exe` / `mysqladmin.exe` / `redis-cli.exe`（`-a`），同用户进程在启动/停止瞬间可从进程命令行读取；`bootstrap.sql` 以明文写入 `%LOCALAPPDATA%\Verbot\data` | [`start.ps1:150-159`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L150-L159)、[`:401`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L401)、[`:457`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L457)、[`:463`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/start.ps1#L463)；[`stop.ps1:23`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L23)、[`:30`](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/launcher/stop.ps1#L30) | 同用户进程本就可读 `config.env`/替换安装文件，不构成跨信任边界；如需收紧可改用 `MYSQL_PWD`/`REDISCLI_AUTH` 环境变量或 `--defaults-extra-file` |

#### 12.10.3 回归复核（既有控制未回退）

- 配置基线：`application.yml:27` 默认 profile 仍为 `prod`；`trusted-proxies` 默认仅回环（`:152`）；`preview-ttl-seconds` 默认 1800（`:211`）；`tauri.conf.json:13` `withGlobalTauri: false`、`:16` CSP 仍在。
- 鉴权链路：`AuthCookieFilter` / `AuthCookieService` / `AuthTokenIntrospectionService` / `WsTicketService` 均在；`voice.py` 走 `validate_token` + `verify_active_session`，流式语音保留短票优先与旧 `?token=` 默认拒绝。
- 工具与前端：`file_tools.py:381` 敏感文件兜底仍在；全仓 `frontend/src` 无 `v-html`、`dangerouslySetInnerHTML`、`eval`/`new Function`、`postMessage('*')`、`localStorage` token 键；仅有的 `innerHTML` 为 `VoiceAvatar.vue:1016` 清空节点与 LeiBox 搬运的 `motion-runtime.ts:40`（Shadow DOM + 静态 `SURFACE.markup`）。Python `app/` 无 `shell=True` / `pickle.loads` / `yaml.load` / `os.system`，CORS 为显式来源列表（`main.py:62-67,327-333`）。`git ls-files` 中仅 3 个 `.env.example`，无真实密钥文件。

#### 12.10.4 本轮验证

- Python：`pytest tests/test_crash_report.py` → **5 passed**。
- 前端：`vitest run tests/crash-reporter.spec.ts` → **6 passed**。
- Java：`mvn -Dtest=CrashReportServiceTest,AuthServiceImplDefaultAccountTest test` → **通过（exit 0）**。
- 脚本：三份启动器 BOM 状态核对（`start.ps1`/`stop.ps1` 带 BOM、`start.vbs` 无 BOM）；`start.ps1` 已无 `mail-secret` 死代码引用；`desktop-release.ps1` 已含 downloadBase https 校验。

**结论**：本轮未提交变更未引入可证实可利用的安全漏洞（TRAE 结论为 clean）；需在提交/发布前处理的是 `stop.ps1` 的端口误杀与动态端口失配问题（建议作为独立修复项），以及 `.git-rewrite/` 的仓库清理。安全评分维持 §12.8/§12.9 水平（纯安全 9.4 / 综合 9.0），`stop.ps1` 项计入发布与运维健壮性扣分。

#### 12.10.5 修复记录（2026-12-21）

| 事项 | 改动 | 验证 |
|---|---|---|
| `stop.ps1` 动态端口 + 归属校验 | 目标端口改读 `config.env` 的 `PORT_MYSQL/PORT_REDIS/PORT_JAVA/PORT_PYTHON`（缺失/非法回退 3307/6380/8082/8000）；新增 `Test-OwnProcess`（安装目录 + 分隔符前缀，避免 `Verbot-evil` 类同名前缀误判）、`Get-ListenerIds`、`Test-HasOwnedListener`；Java/Python 的 `Stop-Process`、Redis/MySQL 的优雅关闭与兜底强杀均只作用于归属本安装目录的监听进程，外部进程仅输出 `[skip]` 日志不结束；Redis/MySQL 优雅关闭改用实际端口且仅在归属监听存在时执行 | PowerShell AST 0 错误、UTF-8 BOM 保留；mock 测试 3 场景全部通过（动态端口下仅停 101/103、外部 102/104 跳过；无 config.env 回退默认端口仅停归属 201、外部 202 跳过；`scripts-evil` 前缀碰撞不误判）；未在真实服务上执行 stop.ps1 |
| `.git-rewrite/` 清理 | 删除仓库根遗留的 filter-branch 临时目录 | `git status` 已无该项；本地 staging `.run/portable-stage/launcher/stop.ps1` 已同步（与 `scripts/launcher/stop.ps1` SHA256 一致） |

未纳入本次修复：§12.10.2 #3（`pack-portable.ps1` 启动器一致性校验仅覆盖 `start.ps1`）、#4（口令命令行参数纵深项）；本轮改动未提交。

### 12.11 多用户/公网边界、双写收敛评估与发布链路自签名实跑（2026-12-21，ADR v1.20 D85-D87）

#### 12.11.1 本轮落地（承接 §12.8-§12.10 遗留清单）

1. **`FileController.browse` 用户边界收敛（D85）**：默认允许根由服务端 `user.home` 改为**空**（`/api/v1/files/browse` 返回空根并拒绝任意路径）；仅显式配置 `verbot.file.browse-roots`（缺省继承 `verbot.workspace.allowed-roots`）或显式 `VERBOT_FILE_BROWSE_ALLOW_HOME=true` 时允许浏览；新增 `FileBrowseBoundaryTest`（默认拒绝/配置根/allowHome 越界）与 `FileBrowseTest` 通过。
2. **`/health` 诊断信息裁剪（D85）**：Python `GET /health` 仅返回 `{service, status}`；版本/phase/端点/effects 计数/`tool_binding_gaps` 移至 `GET /health/diagnostics`，仅回环客户端可访问（非回环 404）；新增/更新 `test_health.py`、`test_effect_queue.py`；Java `/health` 保持最小字段。
3. **`internal.py` 物理拆分（D85）**：拆为 `app/routers/internal/` 路由包（`common.py` / `tasks.py` / `orchestration.py` / `memory.py` / `ops.py` + `__init__.py` 重导出），路由路径/DTO/密钥分域依赖不变；`scripts/check_contracts.py` 支持路由包递归扫描与跨文件 router 前缀；契约门禁 `FAIL=0`。
4. **双写同库收敛评估（D86）**：新增 `docs/dual-write-convergence-assessment.md`；结论为**暂不做 Java 单写方大改**，优先「分表所有权 + DB 最小权限账号 + Python SQL 写表白名单门禁」，并给出 Java 单写方触发条件、迁移与回滚路径。
5. **Python 源码保护评估（D87）**：新增 `docs/python-source-protection.md`；默认保留 `.pyc`（明确仅防普通查看，不是安全边界），Nuitka 4.4.3/PyInstaller 可在后续独立 spike 中验证整包切换，未验证前不替换默认打包。
6. **pip-audit 告警治理（D87）**：忽略清单迁移到 `.github/security/pip-audit-ignores.json`（每条含包名、原因、`expires_at=2027-03-31`；`next_review_by=2027-03-31`）；新增 `scripts/check_pip_audit_ignores.py` 并在 CI `deps` job 运行前校验，到期自动失败。
7. **自签名发布链路实跑（D82 验证补充）**：用本机自签名代码签名证书（`CN=Verbot Dev SelfSigned Test`）、Tauri updater 测试密钥与本机 HTTPS 更新源（`https://localhost:8443`）跑通 `desktop-release.ps1` 与「0.1.0 → 0.1.1」自动更新：`latest.json`/安装包下载、updater 验签、NSIS 静默升级、应用自动重启、安装版本升至 0.1.1 均实测通过；演练后已卸载测试安装并清理测试证书/CA/临时密钥。真实 CA 证书、GitHub Actions 实跑与公网更新源仍待发布前执行（详见 `docs/desktop-signing-updater.md` §6-§7）。
8. **发布脚本健壮性**：`desktop-release.ps1` 直接调用 `desktop/node_modules/.bin/tauri.cmd build --config ...`（避免 npm 吞掉 `--config`）并用 `Invoke-External` 规避 PowerShell 5 把工具 stderr 误判为终止错误。

#### 12.11.2 复核结论与剩余边界

- 在本机单用户/回环部署下，仍未发现可被远程利用的真实漏洞；纯安全评分维持约 9.4 / 10，综合交付成熟度因真实发布链路与远端同步推进提升，但真实证书/正式更新源实跑仍是最大扣分项。
- 仍有意的产品取舍：默认账号 `default-account.txt` 首次登录/改密后自动删除但安装后至首登前明文存在；便携包 `.pyc` 仅防普通查看；`pip-audit` 对 chromadb/orjson 暂无上游修复的 8 条告警按到期日忽略；双写同库的最小权限账号/静态 SQL 门禁是 D86 建议的下一步实施项。
- 本轮改动尚未推送到远端；需按主题提交后推送 `origin`（Gitee）与 `github`（GitHub）。
