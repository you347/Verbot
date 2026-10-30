# 卡片 ②：唤醒回落 · Java 侧 执行报告

- 角色：AG-WAKE-JAVA
- 日期：2026-10-28（本机时钟已过 0 点，日志时间戳为 2026-10-29）
- 范围：仅 `backend-java/**` 与 `contracts/openapi/java-api.yaml`
- 结论：端点已实现并通过单测与真实 curl 验证；未改动 `ai-python/**`、`frontend/**`

---

## 一、交付内容

### 1.1 新增端点

```
POST /api/v1/internal/wake/execute
Header: X-Internal-Key: <VERBOT_INTERNAL_KEY>
Body:   {"user_id":1,"agent_id":1,"input_text":"...","workspace_path":"...","session_id":"..."}
200:    {"code":200,"message":"成功","data":{"task_id":52,"status":"executing"}}
40001:  参数缺失 / user 不存在 / agent 不存在或不属于该 user
401:    内部密钥缺失或不匹配
```

实现完全复用 `TaskServiceImpl#createAndDispatch(long, TaskCreateRequest)`（即现有的
`create()` + `execute()` 路径），没有另写建任务逻辑：

- `parent_task_id` 保持为空（`create()` 不写该列）
- `session_id` 有值则透传；为空时由 `create()` 生成 UUID
- `input_type` 固定 `text`，`command_mode` 固定 `goal`
- `workspace_path` 请求未带时回落到 Agent 配置的工作区（`tasks.workspace_path` 为 NOT NULL）
- token 预算仍走 `create()` 的既有逻辑（请求未带 → 取用户设置默认值）
- 单 Agent 活跃任务上限 8 条、Agent 归属校验等既有约束全部保留，内部通道不绕过

### 1.2 新增文件

| 文件 | 说明 |
| --- | --- |
| `backend-java/src/main/java/com/verbot/internal/controller/InternalWakeController.java` | 控制器，`POST /api/v1/internal/wake/execute` |
| `backend-java/src/main/java/com/verbot/internal/service/InternalWakeService.java` | 服务接口 |
| `backend-java/src/main/java/com/verbot/internal/service/InternalWakeServiceImpl.java` | user 存在性 + agent 归属校验，委托 `createAndDispatch` |
| `backend-java/src/main/java/com/verbot/internal/dto/WakeExecuteRequest.java` | 请求 DTO（`@NotNull/@NotBlank`） |
| `backend-java/src/main/java/com/verbot/internal/dto/WakeExecuteData.java` | 响应 DTO（`task_id` / `status`） |
| `backend-java/src/test/java/com/verbot/internal/service/InternalWakeServiceImplTest.java` | 5 个用例 |
| `backend-java/src/test/java/com/verbot/internal/controller/InternalWakeControllerTest.java` | 4 个用例（standalone MockMvc） |
| `backend-java/src/test/java/com/verbot/internal/security/InternalKeyInterceptorTest.java` | 4 个用例 |

### 1.3 改动文件（两个必改鉴权注册）

1. `backend-java/src/main/java/com/verbot/common/config/InternalKeyConfig.java:33`

```java
registry.addInterceptor(new InternalKeyInterceptor(internalKey))
        .addPathPatterns("/api/v1/callback/**")
        .addPathPatterns("/api/v1/internal/**");   // 新增
```

2. `backend-java/src/main/java/com/verbot/common/config/SaTokenConfig.java:47`

```java
// 放行：内部命令通道（唤醒回落等，由 X-Internal-Key 拦截器负责）
.excludePathPatterns("/api/v1/internal/**")        // 新增
```

3. `backend-java/src/main/java/com/verbot/common/security/InternalKeyInterceptor.java:57`
   - 仅更新「密钥未配置」日志文案，覆盖 `/api/v1/internal/**`；校验逻辑不变。

4. `contracts/openapi/java-api.yaml`
   - `:3754` 新增 path `/api/v1/internal/wake/execute`（`security: internalKey`）
   - `:6832` 起新增 schema：`WakeExecuteRequest` / `WakeExecuteData` / `WakeExecuteResponse`
   - `:3803` `internalKey` securityScheme 描述补充 `/api/v1/internal/**`

---

## 二、测试

### 2.1 命令

```powershell
cd backend-java
mvn -o test
```

（本机 `MYSQL_PASSWORD=123456` 只影响启动，`mvn test` 为纯 Mockito 单测，不连 MySQL / Redis / Python。）

### 2.2 原始输出（节选）

```
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 1.350 s -- in com.verbot.internal.controller.InternalWakeControllerTest
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.009 s -- in com.verbot.internal.security.InternalKeyInterceptorTest
[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.103 s -- in com.verbot.internal.service.InternalWakeServiceImplTest
[INFO] Tests run: 117, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

基线 104 + 新增 13 = **117 全绿**。

### 2.3 覆盖点

| 用例 | 断言 |
| --- | --- |
| 成功（带 workspace/session） | 返回 `task_id`、`status=executing`；透传 workspace/session；`input_type=text`、`command_mode=goal` |
| 成功（不带 workspace/session） | workspace 回落 Agent 配置；session 为 null 交给服务端生成 |
| agent 不属于该 user | `BusinessException(40001, "agent_id 不存在或不属于该 user_id")`，且不调用 `createAndDispatch` |
| user 不存在 | `BusinessException(40001, "user_id 不存在")`，且不建任务 |
| user 已软删 | `40001`，且不查 agent、不建任务 |
| 缺 `user_id` / `agent_id` / `input_text` | HTTP 400 + body `code=40001` |
| 不带 `X-Internal-Key` / 密钥不匹配 / 服务端密钥为空 | 拦截器返回 false，HTTP 401 + `code=40101` |

---

## 三、启动与 curl 验证

### 3.1 启动（Java 单服务重启）

当前 shell 有 `MYSQL_PASSWORD=123456`（会覆盖配置里的 `verbot123`），且 `stack.ps1 stop`
会连带停掉 ai/web；因此本次只重启 Java，Python 保持运行以便派发成功：

```powershell
# 停掉旧 Java（pid 文件里是 mvn 的 cmd 父进程）
taskkill /PID 9404 /T /F

$env:MYSQL_PASSWORD='verbot123'
$env:MYSQL_HOST='localhost'
$env:MYSQL_PORT='3307'

Start-Process -FilePath 'mvn.cmd' -ArgumentList 'spring-boot:run','-q' `
  -WorkingDirectory 'C:\Users\Lenovo\Desktop\Verbot\backend-java' `
  -RedirectStandardOutput 'C:\Users\Lenovo\Desktop\Verbot\.run\logs\java.out.log' `
  -RedirectStandardError  'C:\Users\Lenovo\Desktop\Verbot\.run\logs\java.err.log' `
  -WindowStyle Hidden -PassThru
```

健康检查：

```
GET http://127.0.0.1:8082/health
{"code":200,"message":"成功","data":{"service":"verbot-backend","port":"8082","status":"UP","timestamp":"2026-10-29T00:02:06.5152577"}}
```

### 3.2 curl 结果（原始输出）

> 说明：本机 PowerShell 5.1 直接把含双引号的 JSON 传给 `curl.exe` 会被剥引号导致
> 「请求体格式错误」，故把请求体写入 UTF-8（无 BOM）文件后用 `--data-binary "@file"` 发送。

**① 不带 X-Internal-Key → 401**

```powershell
curl.exe -s -o - -w "`nHTTP %{http_code}`n" -X POST http://127.0.0.1:8082/api/v1/internal/wake/execute -H "Content-Type: application/json" -d '{"user_id":1,"agent_id":3,"input_text":"列出任务列表"}'
```

```
{"code":40101,"message":"未登录或 Token 失效"}
HTTP 401
```

**② 缺 input_text → 40001**

```
{"code":40001,"message":"参数校验失败: inputText 不能为空"}
HTTP 400
```

**③ agent 不属于该 user → 40001**

```
{"code":40001,"message":"agent_id 不存在或不属于该 user_id"}
HTTP 400
```

**④ user 不存在 → 40001**

```
{"code":40001,"message":"user_id 不存在"}
HTTP 400
```

**⑤ 成功（user_id=1，agent_id=1）**

```powershell
$key = $env:VERBOT_INTERNAL_KEY
curl.exe -s -o - -w "`nHTTP %{http_code}`n" -X POST http://127.0.0.1:8082/api/v1/internal/wake/execute `
  -H "Content-Type: application/json; charset=utf-8" -H "X-Internal-Key: $key" `
  --data-binary "@.run/wake-ok1.json"
```

```
{"code":200,"message":"成功","data":{"task_id":52,"status":"executing"}}
HTTP 200
```

任务落库确认（`tasks` 表）：

```
mysql> SELECT id,user_id,agent_id,title,status,session_id,parent_task_id,workspace_path
    -> FROM tasks WHERE id=52;
52  1  1  列出任务列表  error  2c3b78da-1888-4f5e-9453-a719aefc5704  NULL  C:/Users/Public/VerbotDemo
```

- `parent_task_id = NULL`：符合契约
- `session_id` 为服务端生成的 UUID：符合契约
- `workspace_path` 回落为 Agent 配置的 `C:/Users/Public/VerbotDemo`：符合预期
- Java 日志确认已派发并收到 Python 回调：

```
==> Parameters: 52(Long), 1(Long), 0(Integer)         # 查询归属
==> Parameters: executing(String), ..., 52(Long), 1(Long)   # 置 executing
==> Parameters: 52(Long), 1(Integer), 任务已下发执行(String), action(String), executing(String), ...
2026-10-29T00:02:49.514+09:00  INFO ... CallbackServiceImpl : 回调落库 tasks: task_id=52 status=error
```

---

## 四、已知限制 / 需要知会

1. **验收示例的 `agent_id=3` 在本机库里不存在**。本机 `agent_configs` 仅有一条
   `id=1, user_id=1` 的演示 Agent（`database/seed.sql`）；用 `agent_id=3` 调用的实际结果是
   `40001 agent_id 不存在或不属于该 user_id`（归属校验按预期生效），成功用例改用 `agent_id=1` 验证。
2. **任务最终状态为 `error`，不是端点问题**。Python 收到执行指令后回调
   `ApiError: 资源不存在`（演示 API Key 为 `sk-demo-****`、`is_active=0`，上游模型不可用）。
   端点本身返回 `executing` 且派发链路完整，这属于演示数据/上游模型问题。
3. **`workspace_path` 落库策略**：请求未带 → Agent 配置；Agent 也未配 → 写空串（列 NOT NULL），
   不会写 null。若后续要求「必须显式指定工作区」，需在此处改为 40001。
4. **内部通道不做用户侧二次认证**：仅校验 user 存在、agent 归属；不校验用户 `status`、
   Agent 启停状态（`idle/running`）。这是本卡契约约定的边界（来源可信性由 X-Internal-Key 保证）。
5. **既有约束仍然生效**：单 Agent 活跃任务上限 8 条、Agent 必须绑定可用 API Key；
   超限/密钥缺失仍返回 40001，内部通道不会为「唤醒」开绿灯。
6. **测试为纯单测**：`InternalWakeControllerTest` 用 standalone MockMvc（注册了 SNAKE_CASE 的
   Jackson 3 `JsonMapper`），不启动 Spring 容器；两个鉴权配置的注册顺序/路径由 curl 实测覆盖。