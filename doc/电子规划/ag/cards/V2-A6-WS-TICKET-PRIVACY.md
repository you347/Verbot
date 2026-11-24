# V2-A6 · WS ticket 与传输隐私（P0）— Stage V2 Phase A

- 依据：`AG-V2-PhaseA-派发说明.md` §1/§3；`output/verbot-agent-product-research-2026-11-24.md` §3.2/§4.5/§7.2。
- 基线：D1-3 合并后的 master；A3 合并后开工（共享 `frontend/src/ws/client.ts`）。
- 性质：**传输鉴权与文案修正实现卡**；无新表/迁移，不新增依赖/密钥；旧 `?token=` 默认关闭但保留受控迁移开关。

## 1. 目标

1. **不再把用户 JWT 放 URL**：前端连接 WS 前先向 Java 换取短期、一次性、绑定当前用户的 ticket；WS URL 只带 ticket。
2. **一次性与短 TTL**：ticket 有效期 ≤ 60 秒、只能成功消费一次；过期/重放/换用户/换 Origin 均拒绝。
3. **兼容迁移**：Python 默认只接受 ticket；`?token=` 仅由显式配置 `ws_allow_jwt_query=true` 临时放行，默认 false；前后端同一版本切换，不出现半可用。
4. **日志/错误不泄密**：应用日志、异常、审计不打印 JWT/ticket 明文；前端不把 ticket 写 localStorage/console；错误信息只说明失败类别。
5. **数据流说明准确**：新增仓库内数据流/隐私说明，明确本地存储、云端 LLM/ASR/TTS 的数据边界；不得宣称“数据不出设备”。若官网源码不在本仓库，报告说明边界，不代改外部站点。
6. **现有安全基线不回退**：Origin 校验、JWT 签名/exp、缺 secret fail-closed、用户连接隔离保持不变。

## 2. 非目标

- 不做 OAuth/OIDC、cookie 会话重构、设备码、刷新 token 体系。
- 不做数据留存 TTL/自动清理作业、审计正文分级存储（后续 B/C）。
- 不改 Java 用户登录/JWT 签发语义；不新增第二套用户身份。
- 不新增第三方依赖；不引入新的共享密钥（复用现有 `JWT_SECRET` 或 Redis）。
- 不改 WS 事件类型/业务负载（A3 负责）。

## 3. 可写白名单

### Java

- `backend-java/src/main/java/com/verbot/**`（新增 `WsTicketController`/`WsTicketService` 或等价；仅 auth/ws 相关包）
- `backend-java/src/main/java/com/verbot/**/config/**` 或 `application.yml`（仅 ticket TTL/开关；默认安全）
- 对应 `backend-java/src/test/java/**`
- `contracts/openapi/java-api.yaml`（additive：`POST /api/v1/ws-ticket` 请求/响应/错误）

### Python

- `ai-python/app/routers/ws.py`（ticket 校验/一次性消费；Origin/身份逻辑保持）
- `ai-python/app/core/config.py`（additive：`ws_allow_jwt_query` 默认 false、ticket TTL/Redis key 前缀）
- `ai-python/tests/**`
- 契约：`contracts/ws/events.md`（鉴权段改为 ticket，注明迁移开关；不删旧事件字段）

### 前端

- `frontend/src/ws/client.ts`（连接前取 ticket；重连重新取；不记录明文）
- `frontend/src/api/wsTicket.ts`（新建）或 `frontend/src/api/auth.ts`（additive）
- `frontend/tests/**`

### 文档/报告

- `doc/电子规划/ag/design/数据流与隐私说明.md`（新建）或仓库既有等价文档（先查重）
- `doc/电子规划/ag/report/V2-A6-报告.md`

**不改**：DB/schema、orchestrator、审批 service、outputs、团队/Office、Dashboard/Outputs IA、登录/JWT 生成语义。

## 4. 动作

### 4.1 Java 签发

- 新增 owner-only `POST /api/v1/ws-ticket`（需用户 JWT）：
  - 响应 `{ ticket, expires_in }`；ticket 绑定 `user_id`、`jti`、`scope=ws`、`exp`（≤60s）、可选 `origin`；
  - 实现二选一（报告写明）：
    - **签名 ticket**：复用 `JWT_SECRET` HS256，claims 含 scope/jti/user_id/exp；Python 验签后用 Redis `SET NX EX` 消费 jti；
    - **不透明 ticket**：Java 生成随机值写 Redis（短 TTL），Python `GETDEL` 消费；两边使用同一 Redis 配置。
  - 拒绝未登录/被禁用用户；不把 ticket 写日志。
- 速率/滥用：同一用户短时间大量申请可限流（轻量，复用现有基础设施；若没有则记录并报告，不新依赖）。

### 4.2 Python 校验

- WS 端点优先读取 `ticket` 查询参数：
  - 验签/查 Redis → 校验 scope=ws、user_id、exp、jti 未消费 → 原子消费（SETNX/GETDEL）→ 建立连接；
  - 失败一律 1008，不区分“过期/伪造/已用”的细节给客户端（日志可分类但不含明文）。
- `token` 参数：
  - `ws_allow_jwt_query=false`（默认）→ 直接拒绝，错误提示使用 ticket；
  - true → 保留旧校验路径（迁移窗口），报告明确这是临时降级。
- Origin 校验保持最先执行；ticket 不替代 Origin。
- 连接日志只记 user_id/结果/原因类别，不记 ticket/JWT/完整 URL query。

### 4.3 前端切换

- `WsClient.connect()` 前调用 Java 取 ticket（带现有用户 JWT header），URL 使用 `?ticket=`；失败时进入 `reconnecting` 并按退避重试，不无限快速重试。
- 重连每次取新 ticket；不缓存跨连接复用；不写 localStorage/sessionStorage/console；异常对象不携带 ticket。
- 旧后端/旧配置兼容：若取 ticket 端点 404，明确提示版本不匹配（不自动回退到 URL JWT，除非构建期显式开关）。

### 4.4 隐私说明

- 新文档至少写清：
  - 本地保存：任务/消息/步骤/产物/记忆的存储位置与生命周期（以代码为准，不夸大）；
  - 离开设备：LLM 推理、ASR/TTS、可能的 MCP/外部工具体的数据与目的地类别；
  - 用户可控项：工作区选择、工具审批、密钥配置；不承诺“全部本地”；
  - 未验证/未知项单列。
- 若官网源码在本仓库/工作区可见，仅修正与研究一致的错误事实（端口/延迟/“数据不出设备”）；若不可见，报告说明不代改。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 无 ticket/过期/伪造/重放/换用户 → 1008 拒绝；Origin 仍先校验 | Python 单测 |
| V-2 | 同一 ticket 只能成功一次；TTL ≤60s；正常连接可用 | Java + Python 单测 |
| V-3 | 默认 `?token=` 拒绝；显式开关可临时放行且报告标注 | 配置测试 |
| V-4 | 前端每次连接/重连取新 ticket；无明文存储/日志；失败可见可重试 | 前端 vitest + 真 DOM（可得时） |
| V-5 | 用户 JWT 不再出现在 WS URL；日志样例无 ticket/JWT；连接隔离/心跳零回归 | 真 E2E + 日志检查 |
| V-6 | 数据流说明与实现一致；零新依赖/表/迁移；官网不可见时明确边界 | 文档 + `git diff` |

## 6. 测试与停手

- 定向：Java ticket 签发/限流；Python ws 鉴权矩阵；前端 ws client vitest + type-check。
- 真 E2E（主控）：真实登录 → 取 ticket → WS 连接/重连；抓取 URL 与日志确认无 JWT；重放 ticket 被拒。
- 不重启/杀服务由卡内执行；需要重启以生效时由主控统一安排。
- 停手：需要新依赖/新共享密钥/OAuth/cookie 重构、需要改登录/JWT 生成、需要新增 DB、需要清数据 → 停并贴证据。
- 报告：ticket 方案二选一及理由、TTL/一次性实现、迁移开关、日志脱敏证据、数据流说明、原始测试输出、未实测项（代理/网关访问日志、时钟偏差、Redis 故障降级）。