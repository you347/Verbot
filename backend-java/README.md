# backend-java —— Verbot Java 后端（Spring Boot 4.0.8 / JDK 21）

Verbot（沃博特）多智能体桌面 AI 协作助手的 Java 后端，监听 **8082**，
**仅提供 HTTP REST 接口，不提供任何 WebSocket 端点**（WebSocket 全部在 Python :8000，Java 只签发一次性 WS ticket）。

- 工程定位：Java 管稳态（用户、配置、审计数据），**不做 AI 判断**；
- 依据契约：`contracts/openapi/java-api.yaml`（对外接口唯一真源）、
  `contracts/openapi/python-internal.yaml`（Java → Python 内部接口）、
  `doc/架构决策记录.md`、`doc/文档索引与效力等级.md`；
- 数据流：`Vue(:5175) --HTTP--> Java(:8082) --HTTP + X-Internal-Key--> Python(:8000)`。

---

## 一、启动步骤

> 前置：先启动依赖服务 MySQL(3307，容器内 3306) 与 Redis(6380，容器内 6379)。

```powershell
# 0) R-03 起 Redis 启用 requirepass：先设置口令（未设置时 compose 直接失败）
$env:REDIS_PASSWORD = '<本地口令>'

# 1) 启动依赖（MySQL + Redis，Docker）
.\scripts\dev.ps1 start

# 2) 启动 Java 后端（仓库不含 Maven Wrapper，统一用全局 mvn；安全默认 prod，本地显式 dev）
cd backend-java
$env:SPRING_PROFILES_ACTIVE = 'dev'
mvn spring-boot:run
```

启动成功后访问健康检查：<http://localhost:8082/health>

接口文档（SpringDoc Swagger UI）：<http://localhost:8082/swagger-ui.html>

### 关于 Maven

本仓库**不包含 Maven Wrapper**（wrapper 脚本与 `.mvn/wrapper/` 均不存在），统一使用本机安装的 Maven
（建议 3.9+，`mvn -v` 有输出）：

```powershell
mvn -f backend-java/pom.xml spring-boot:run
```

也可在 IDE 中直接运行 `VerbotApplication`。不要为了文档一致而自行添加 wrapper（会改变仓库结构）。

---

## 二、端口与关键配置

| 项 | 值 | 来源 |
|---|---|---|
| HTTP 端口 | 8082 | `application.yml` → `server.port` |
| MySQL | localhost:3307（容器内 3306）/ 库 `verbot` | `application-dev.yml` → `spring.datasource` |
| Redis | localhost:6380（容器内 6379） | `spring.data.redis` |
| Python 内部接口 | http://localhost:8000 | `verbot.python-base-url` |
| 前端放行来源（CORS） | http://localhost:5175 | `verbot.cors.allowed-origins` |
| 默认激活 profile | `prod`（本地开发显式 `SPRING_PROFILES_ACTIVE=dev`） | `spring.profiles.active` |

### 必须通过环境变量注入的密钥（安全基线，禁止硬编码）

| 环境变量 | 用途 | 说明 |
|---|---|---|
| `VERBOT_INTERNAL_KEY` | 内部回调共享密钥 `X-Internal-Key` | **留空则拒绝所有 `/api/v1/callback/**` 请求**（安全优先） |
| `MYSQL_PASSWORD` | 数据库密码 | dev 默认 `verbot123`（与 `scripts/docker-compose.yml` 一致），生产必须覆盖 |
| `REDIS_PASSWORD` | Redis 访问口令 | R-03 起 `scripts/docker-compose.yml` 启用 requirepass（未设置时 compose 直接失败）；Java/Python 均读取该变量，留空表示连接无密码实例 |
| `JWT_SECRET` | JWT / WS ticket 签名共享密钥 | Java 与 Python 必须一致；未配置时 WS ticket 签发与建连 fail-closed |

```powershell
# 联调内部回调前，先设置共享密钥（Java 与 Python 两侧必须一致）
$env:VERBOT_INTERNAL_KEY = "<与 Python 侧一致的共享密钥>"
```

---

## 三、两条鉴权通道（彻底分离）

| 通道 | 适用路径 | 凭证 | 实现 |
|---|---|---|---|
| 用户侧 | `/api/v1/**`（除 auth、callback） | `Authorization: Bearer <JWT>`（有效期 2 小时） | Sa-Token（`SaTokenConfig`） |
| 内部回调 | `/api/v1/callback/**` | `X-Internal-Key: <共享密钥>` | 自定义拦截器（`InternalKeyInterceptor` + `InternalKeyConfig`） |

免鉴权路径：`/api/v1/auth/**`、`/health`、`/swagger-ui/**`、`/v3/api-docs/**`。

---

## 四、统一响应体与错误码

所有响应统一为：

```json
{ "code": 200, "message": "成功", "data": { } }
```

分页时 `data` 为 `{ "records": [], "total": 0, "page": 1, "size": 20 }`（`PageResult`）。

错误码（已冻结，见 `common/api/ResultCode.java`）：
`200` 成功 / `40001` 参数校验失败 / `40002` 验证码错误或过期 / `40003` 手机号或邮箱格式错误 /
`40101` 未登录或 Token 失效 / `40301` 无权限访问 / `40401` 资源不存在 / `40402` Agent 不存在 /
`40901` 账号已存在 / `40902` 手机号已注册 / `40903` 邮箱已被绑定 / `42901` 请求过于频繁 /
`50001` 服务器内部错误。

> 注：`40402` 在 `java-api.yaml` 中写作「用户不存在」，与规范文件表述冲突，代码以规范文件为准
> 并在 `ResultCode` 中留有注释，联调前需统一。

---

## 五、目录结构（24 个包）

```
src/main/java/com/verbot/
├─ VerbotApplication.java          启动类（@MapperScan("com.verbot.**.mapper")）
├─ auth/                           登录/注册/验证码/设备码/WS ticket
├─ user/ apikey/                   用户资料、用户设置、API Key（掩码返回）
├─ agent/ agentrun/ skill/         Agent 配置与运行态、Skill、回收站
├─ task/ session/ team/            任务、会话、团队编排与内部派发
├─ conversation/ message/          历史对话、通信消息
├─ output/ file/ workspace/        产出、上传文件、工作区
├─ memory/ notification/           记忆、通知与未读计数
├─ search/ schedule/ report/ usage/ 搜索、调度、报告、用量
├─ event/ internal/ callback/      事件日志、内部接口、Python 回调
└─ common/                         统一响应体、错误码、全局异常、Jackson、CORS、
                                   Sa-Token、Redis、X-Internal-Key 拦截器、健康检查
```

`src/main/resources/`：`application.yml`（公共）、`application-dev.yml`（开发环境）、`mapper/`（MyBatis XML，暂空）。

---

## 六、实现状态（以代码为准）

当前 `src/main/java/com/verbot/` 为 24 个包、23 个 `*ServiceImpl`，认证、任务、Agent、团队、记忆、
通知、产出、文件、工作区、搜索、调度、报告、用量、事件日志与回调均有实现，不再是空骨架。

- **认证**：注册/登录（账号密码、手机验证码、邮箱验证码）/刷新/重置密码/绑定邮箱/检查手机号，
  验证码真实入库（6 位、5 分钟、60 秒限流、失败 5 次作废、一次性核销）；邮箱验证码经
  `SmtpVerificationCodeSender` 投递，手机短信渠道尚未接入（调用会得到明确的业务错误）。
- **实时通道**：Java 只签发一次性 WS ticket（`POST /api/v1/ws-ticket`），不提供 WebSocket；
  状态推送与语音流由 Python :8000 承担。
- 代码内仍留有 6 处 P1 期遗留待办注释（2026-11-27 现采，R-07/W9 清理），不代表对应接口未实现。

### 已实现的真实逻辑（摘录）

- 验证码服务（`VerificationCodeServiceImpl`）：6 位数字生成、SHA-256 摘要入库、
  5 分钟有效期、失败 5 次作废、同 target+scene 60 秒限流、一次性核销。
- SHA-256 工具（`common/util/HashUtils`）、BCrypt 密码器（`common/config/CryptoConfig`，cost=10）。
- 任务运行态、事件日志、WS ticket、Python 回调与内部接口等（见各模块 ServiceImpl 与 `contracts/`）。

---

## 七、命名与编码硬约束（易踩坑）

1. **包名一律 `jakarta.*`**：Spring Boot 4 基于 Jakarta EE 11（Tomcat 11 / Hibernate ORM 7），
   网上多数教程仍是 Boot 3 的 `javax.*` 写法，复制前务必核对。
2. **Java 字段保持 camelCase**：对外 JSON 由 Jackson 全局映射为 snake_case
   （`spring.jackson.property-naming-strategy: SNAKE_CASE`），
   **不要为了对外格式把字段写成下划线**。
3. **API 路径段与 JSON 字段统一 snake_case**：如 `/api/v1/api_keys`、
   `/api/v1/agents/{agent_id}/conversations`、`phone_code`。
4. **Spring Boot 4 starter 更名**：`spring-boot-starter-web` → `spring-boot-starter-webmvc`；
   Spring Boot 4 默认使用 **Jackson 3**（`tools.jackson.*`，注解仍在 `com.fasterxml.jackson.annotation`）。

---

## 八、版本号核对提醒（重要）

`pom.xml` 顶部 `<properties>` 中以下第三方 starter 版本号**无法在本机确认**，
依赖中央仓库实际发布情况，联调前必须逐一核对后固定（详见 `pom.xml` 文件头注释）：

| 属性 | 依赖 | 规范约束 |
|---|---|---|
| `mybatis-plus.version` | `com.baomidou:mybatis-plus-spring-boot4-starter` | artifactId 固定，版本待核对 |
| `sa-token.version` | `cn.dev33:sa-token-spring-boot4-starter` | 要求 ≥ 1.46.0 |
| `springdoc.version` | `org.springdoc:springdoc-openapi-starter-webmvc-ui` | 需支持 Spring Boot 4 |

Spring Boot 本体版本固定为 **4.0.8**、JDK 固定为 **21**，不得自行改动。

---

## 九、排错

| 现象 | 原因与处理 |
|---|---|
| 启动即报数据库连接失败 | 未执行 `.\scripts\dev.ps1 start`；或 MySQL 未就绪。dev profile 已设 `initialization-fail-timeout: -1`，一般不影响启动 |
| 回调接口返回 401 `{code:40101}` | `VERBOT_INTERNAL_KEY` 未设置或与 Python 侧不一致 |
| 用户侧接口返回 401 `{code:40101}` | 未带 `Authorization: Bearer <JWT>` 或 Token 过期 |
| 前端请求被 CORS 拦截 | 后端只放行 `http://localhost:5175`，改端口后需同步 `verbot.cors.allowed-origins` |
| `mvn` 命令找不到 | 本仓库不含 Maven Wrapper，需安装 Maven 3.9+ 并确保 `mvn -v` 有输出；或在 IDE 运行 `VerbotApplication` |