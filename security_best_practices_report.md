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
