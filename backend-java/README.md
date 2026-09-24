# backend-java —— Verbot Java 后端（Spring Boot 4.0.8 / JDK 21）

Verbot（沃博特）多智能体桌面 AI 协作助手的 Java 后端，监听 **8080**，
**仅提供 HTTP REST 接口，不提供任何 WebSocket 端点**（实时链路唯一 WS 端点在 Python :8000）。

- 工程定位：Java 管稳态（用户、配置、审计数据），**不做 AI 判断**；
- 依据契约：`contracts/openapi/java-api.yaml`（对外接口唯一真源）、
  `contracts/openapi/python-internal.yaml`（Java → Python 内部接口）、
  `doc/架构决策记录.md`、`scaffold_spec.md`；
- 数据流：`Vue(:5173) --HTTP--> Java(:8080) --HTTP + X-Internal-Key--> Python(:8000)`。

---

## 一、启动步骤

> 前置：先启动依赖服务 MySQL(3306) 与 Redis(6379)。

```powershell
# 1) 启动依赖（MySQL + Redis，Docker）
.\scripts\dev.ps1 start

# 2) 启动 Java 后端
cd backend-java
.\mvnw spring-boot:run        # 若尚无 mvnw 包装器，见下方「关于 mvnw」
```

启动成功后访问健康检查：<http://localhost:8080/health>

接口文档（SpringDoc Swagger UI）：<http://localhost:8080/swagger-ui.html>

### 关于 mvnw

本工程当前只提供 `pom.xml`，**未包含 Maven Wrapper 脚本**（`mvnw` / `mvnw.cmd` 与
`.mvn/wrapper/`）。两种启动方式：

```powershell
# 方式 A：本机已装 Maven，直接用 mvn
mvn -f backend-java/pom.xml spring-boot:run

# 方式 B：先生成包装器（推荐，与 README.md 「本项目用 mvnw」一致）
mvn -f backend-java/pom.xml -N wrapper:wrapper
cd backend-java ; .\mvnw spring-boot:run
```

---

## 二、端口与关键配置

| 项 | 值 | 来源 |
|---|---|---|
| HTTP 端口 | 8080 | `application.yml` → `server.port` |
| MySQL | localhost:3306 / 库 `verbot` | `application-dev.yml` → `spring.datasource` |
| Redis | localhost:6379 | `spring.data.redis` |
| Python 内部接口 | http://localhost:8000 | `verbot.python-base-url` |
| 前端放行来源（CORS） | http://localhost:5173 | `verbot.cors.allowed-origins` |
| 默认激活 profile | `dev` | `spring.profiles.active` |

### 必须通过环境变量注入的密钥（安全基线，禁止硬编码）

| 环境变量 | 用途 | 说明 |
|---|---|---|
| `VERBOT_INTERNAL_KEY` | 内部回调共享密钥 `X-Internal-Key` | **留空则拒绝所有 `/api/v1/callback/**` 请求**（安全优先） |
| `MYSQL_PASSWORD` | 数据库密码 | dev 默认 `verbot123`（与 `scripts/docker-compose.yml` 一致），生产必须覆盖 |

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

## 五、目录结构（13 个模块）

```
src/main/java/com/verbot/
├─ VerbotApplication.java          启动类（@MapperScan("com.verbot.**.mapper")）
├─ common/                         统一响应体、错误码、全局异常、Jackson、CORS、
│                                  Sa-Token、Redis、X-Internal-Key 拦截器、健康检查
├─ auth/                           认证（9 个接口）：controller / dto / entity / mapper / service / enums
├─ user/                          用户设置与资料                 ┐
├─ apikey/                        API Key 增删改查（掩码返回）    │
├─ agent/                         Agent 配置 CRUD / 启停 / 回收站 │
├─ skill/                         内置 Skill（只读）              │
├─ task/                          任务 CRUD 与执行编排            │ 各模块
├─ conversation/                  历史对话（只读）                │ 均为
├─ output/                        产出文件（软删）                │ Controller
├─ notification/                  通知与未读计数                  │ + Service
├─ memory/                        全局记忆 CRUD；私有记忆只读+软删 │ 骨架
├─ search/                        全局搜索聚合                    │
└─ callback/                      Python → Java 回调统一入口（6 个接口）
```

`src/main/resources/`：`application.yml`（公共）、`application-dev.yml`（开发环境）、`mapper/`（MyBatis XML，暂空）。

---

## 六、实现状态（P0 骨架）

| 模块 | 状态 |
|---|---|
| common | 已实现：统一响应体、错误码、全局异常、Jackson snake_case、CORS、Sa-Token、Redis、拦截器、健康检查 |
| auth | 已实现：send-code（验证码签发入库）、check-phone；其余 7 个接口为 TODO(P1) 骨架 |
| callback | 入口与 6 个接口路由已就位；落库逻辑为 TODO(P1) |
| 其余 10 个模块 | Controller + Service 空骨架（类级路由 + 端点清单注释），业务逻辑为 TODO(P1) |

> 骨架代码用 `TODO(P1)` 标注待实现点，**未编写假实现或占位假数据**。
> 未实现的方法统一抛出 `BusinessException(50001, "TODO(P1): ...")`，不会是「看起来能用」的假成功。

### 已实现的真实逻辑

- 验证码服务（`VerificationCodeServiceImpl`）：6 位数字生成、SHA-256 摘要入库、
  5 分钟有效期、失败 5 次作废、同 target+scene 60 秒限流、一次性核销；
  **唯一未完成项**是短信/邮箱投递渠道（已标 TODO(P1)）。
- SHA-256 工具（`common/util/HashUtils`）。
- BCrypt 密码器（`common/config/CryptoConfig`，cost=10）。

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
| 前端请求被 CORS 拦截 | 后端只放行 `http://localhost:5173`，改端口后需同步 `verbot.cors.allowed-origins` |
| 找不到 `mvnw` | 见第一节「关于 mvnw」，先执行 `mvn -N wrapper:wrapper` |