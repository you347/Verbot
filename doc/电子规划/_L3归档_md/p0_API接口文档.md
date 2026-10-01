> **【L3 历史归档 · 已过期，仅供追溯】**
> 本文件是对应 `.docx` 的自动转换副本，**不作为开发依据**。
> 其中的表名、API 路径、阶段归属、沙箱方案、硬件范围等多处已被后续决策推翻。
> 现行唯一真源见 `doc/文档索引与效力等级.md` 的 L1 清单，冲突时以 `doc/架构决策记录.md` 为准。
> 逐条过期项见 `doc/多Agent执行计划.md` 第零章 B6 / B7。

---
**API接口文档**

Verbot 沃博特 - 多智能体桌面AI协作助手系统

文档版本：v2.0 \| 更新日期：2026-09-21 \| 阶段：P0 产品设计

**一、通用规范**

**1.1 基础信息**

  ---------------------- ------------------------------------------
  **项目**               **说明**

  Java后端基础URL        http://localhost:8080

  Python AI核心基础URL   http://localhost:8000

  API前缀                /api/v1

  数据格式               JSON (application/json; charset=utf-8)

  时间格式               ISO 8601 (yyyy-MM-ddTHH:mm:ss.SSSZ)

  字符编码               UTF-8
  ---------------------- ------------------------------------------

**1.2 认证方式**

除登录注册和验证码接口外，所有接口都需要在请求头携带 JWT Token：

Authorization: Bearer \<JWT_TOKEN\>

JWT Token 有效期 2 小时，过期后需通过刷新接口获取新 Token。Token 中包含 user_id，服务端自动提取用于数据隔离。

**1.3 统一响应格式**

{ \"code\": 200, \"message\": \"success\", \"data\": { \... } }

  ---------- -------------- ------------------------------------------------------------------------------------------------
  **字段**   **类型**       **说明**

  code       Integer        200=成功，400=参数错误，401=未认证，403=无权限，404=不存在，409=冲突，429=限流，500=服务器错误

  message    String         状态描述

  data       Object/Array   返回数据，分页时为Page对象
  ---------- -------------- ------------------------------------------------------------------------------------------------

**1.4 分页响应格式**

{ \"code\": 200, \"message\": \"success\", \"data\": { \"records\": \[\...\], \"total\": 100, \"page\": 1, \"size\": 20 } }

**1.5 错误码定义**

  ---------- ---------------- ------------------- ------------------------------------
  **code**   **HTTP状态码**   **说明**            **触发场景**

  200        200              成功                请求处理成功

  40001      400              参数校验失败        必填字段缺失、格式错误

  40002      400              验证码错误或过期    手机/邮箱验证码不匹配或已过期

  40003      400              手机号格式错误      手机号不符合中国大陆11位手机号格式

  40101      401              未登录或Token过期   JWT Token无效或过期

  40301      403              无权限              访问非本人user_id的数据

  40401      404              资源不存在          Agent/Task/API Key不存在

  40402      404              用户不存在          手机号/邮箱未注册

  40901      409              用户名已被占用      注册时username已存在

  40902      409              手机号已被注册      注册时phone已存在

  40903      409              邮箱已被绑定        绑定邮箱时email已被其他账号使用

  42901      429              发送验证码太频繁    验证码发送间隔不足60秒
  ---------- ---------------- ------------------- ------------------------------------

1.6 字段命名约定

字段命名：所有 JSON 字段名与 URL 查询参数名统一使用 snake_case（下划线分隔），不使用 camelCase。Java 侧类字段仍按 Java 惯例使用 camelCase，由 Jackson 全局配置 property-naming-strategy: SNAKE_CASE 自动映射，无需手工转换。

**二、用户认证接口**

Verbot 支持三种登录方式：账号密码登录、手机号验证码登录、邮箱验证码登录。注册时必须提供手机号并进行验证，邮箱为推荐但可选绑定。

**2.1 发送验证码**

**POST /api/v1/auth/send-code** 发送手机或邮箱验证码

用户注册、登录、重置密码时先调用此接口获取验证码。

  ----------- ---------- ---------- ------------------------------------------------
  **参数**    **类型**   **必填**   **说明**

  target      String     是         接收验证码的手机号或邮箱

  type        String     是         用途: register/login/reset_password/bind_email

  area_code   String     否         手机号地区码，固定 +86（仅中国大陆）
  ----------- ---------- ---------- ------------------------------------------------

验证码为 6 位纯数字，有效期 5 分钟。按场景区分，同一 target 同一场景每分钟最多发送 1 次、每天最多 5 次，超出返回 42901。发送通道：短信走阿里云短信服务，邮件走 QQ 邮箱 SMTP。（2026-09-28 定）

**2.2 用户注册**

**POST /api/v1/auth/register** 用户注册（手机号必填，邮箱推荐可选）

  ------------ ---------- ---------- --------------------------------------------------
  **参数**     **类型**   **必填**   **说明**

  username     String     是         账号（类似昵称，3-50字符，唯一）

  password     String     是         密码（6-32字符，BCrypt加密存储）

  phone        String     是         手机号（中国大陆11位）

  phone_code   String     是         手机验证码（通过send-code获取）

  email        String     否         邮箱（推荐绑定，用于登录和找回密码，用户可跳过）
  ------------ ---------- ---------- --------------------------------------------------

说明：注册时手机号和验证码为必填，验证通过才能注册。邮箱为推荐填写项，用户可以选择跳过。username类似昵称，同一系统内必须唯一。

响应 data：

{\
\"user_id\": 1,\
\"username\": \"我的助手小A\",\
\"phone\": \"13800138000\",\
\"token\": \"eyJhbGciOiJIUzI1NiJ9\...\",\
\"expires_in\": 7200\
}

**2.3 用户登录（三种方式）**

**POST /api/v1/auth/login** 用户登录，支持三种方式

**方式一：账号 + 密码登录**

// 请求体 { \"method\": \"password\", \"username\": \"我的助手小A\", \"password\": \"123456\" }

  ---------- ---------- ---------- -----------------------------------
  **参数**   **类型**   **必填**   **说明**

  method     String     是         固定值: password

  username   String     是         注册时填写的账号

  password   String     是         密码
  ---------- ---------- ---------- -----------------------------------

**方式二：手机号 + 验证码登录**

// 请求体\
{\
\"method\": \"phone\",\
\"phone\": \"13800138000\",\
\"phone_code\": \"123456\"\
}

  ------------ ---------- ---------- ---------------------------------------------
  **参数**     **类型**   **必填**   **说明**

  method       String     是         固定值: phone

  phone        String     是         已注册的手机号

  phone_code   String     是         手机验证码（通过send-code获取，type=login）
  ------------ ---------- ---------- ---------------------------------------------

**方式三：邮箱 + 验证码登录**

// 请求体\
{\
\"method\": \"email\",\
\"email\": \"user@example.com\",\
\"email_code\": \"123456\"\
}

  ------------ ---------- ---------- ---------------------------------------------
  **参数**     **类型**   **必填**   **说明**

  method       String     是         固定值: email

  email        String     是         已绑定的邮箱

  email_code   String     是         邮箱验证码（通过send-code获取，type=login）
  ------------ ---------- ---------- ---------------------------------------------

响应 data（三种方式统一）：

{\
\"user_id\": 1,\
\"username\": \"我的助手小A\",\
\"phone\": \"13800138000\",\
\"email\": \"user@example.com\",\
\"has_email\": true,\
\"token\": \"eyJhbGciOiJIUzI1NiJ9\...\",\
\"expires_in\": 7200\
}

**2.4 刷新Token**

**POST /api/v1/auth/refresh** 刷新JWT Token

请求头携带当前有效Token，返回新Token。响应 data：

{\
\"token\": \"eyJhbGciOiJIUzI1NiJ9\...\",\
\"expires_in\": 7200\
}

**2.5 修改密码**

**PUT /api/v1/auth/password** 修改密码（需旧密码验证）

  -------------- ---------- ---------- -----------------------------------
  **参数**       **类型**   **必填**   **说明**

  old_password   String     是         旧密码

  new_password   String     是         新密码，6-32字符
  -------------- ---------- ---------- -----------------------------------

**2.6 通过手机号重置密码**

**POST /api/v1/auth/reset-password** 通过手机验证码重置密码

用户忘记密码时，通过已注册的手机号 + 验证码重置密码。

  -------------- ---------- ---------- ------------------------------------------------------
  **参数**       **类型**   **必填**   **说明**

  phone          String     是         已注册的手机号

  phone_code     String     是         手机验证码（通过send-code获取，type=reset_password）

  new_password   String     是         新密码，6-32字符
  -------------- ---------- ---------- ------------------------------------------------------

**2.7 绑定邮箱**

**POST /api/v1/auth/bind-email** 为已注册用户绑定邮箱

注册时跳过的邮箱可在用户设置中后续绑定。

  ------------ ---------- ---------- --------------------------------------------------
  **参数**     **类型**   **必填**   **说明**

  email        String     是         邮箱地址（未被其他账号绑定）

  email_code   String     是         邮箱验证码（通过send-code获取，type=bind_email）
  ------------ ---------- ---------- --------------------------------------------------

**2.8 检查手机号是否已注册**

**GET /api/v1/auth/check-phone?phone=13800138000** 检查手机号是否已被注册

{ \"code\": 200, \"data\": { \"registered\": true } }

**2.9 注销账号**

**DELETE /api/v1/auth/account** 注销当前用户账号

软注销，设置 is_deleted=1。注销后所有关联数据不可见，但保留30天后物理清除。

**三、用户设置接口**

**3.1 获取用户设置**

**GET /api/v1/users/settings** 获取当前用户设置

{\
\"tts_enabled\": true,\
\"tts_volume\": 80,\
\"tts_scenes\": {\
\"error\": true,\
\"waiting_input\": true,\
\"done\": false,\
\"status_change\": true\
},\
\"theme\": \"dark\",\
\"language\": \"zh-CN\",\
\"workspace_paths\": \[\"C:/Users/Lenovo/Desktop\", \"C:/Users/Lenovo/Documents\"\]\
}

**3.2 更新用户设置**

**PUT /api/v1/users/settings** 更新用户设置

请求体（所有字段可选，部分更新）：

{\
\"tts_enabled\": false,\
\"tts_volume\": 60,\
\"tts_scenes\": { \"done\": true },\
\"theme\": \"light\",\
\"workspace_paths\": \[\"C:/Users/Lenovo/Desktop\"\]\
}

**3.3 获取用户基本信息**

**GET /api/v1/users/profile** 获取当前用户信息

{ \"user_id\": 1, \"username\": \"testuser\", \"phone\": \"13800138000\", \"email\": \"test@example.com\", \"has_email\": true, \"avatar_url\": null }

**3.4 更新用户基本信息（含重新绑定邮箱）**

**PUT /api/v1/users/profile** 更新用户信息

  ------------ ---------- ---------- --------------------------------------------
  **参数**     **类型**   **必填**   **说明**

  username     String     否         修改账号名（唯一性校验）

  email        String     否         重新绑定邮箱（需验证码，走bind_email流程）

  avatar_url   String     否         头像路径
  ------------ ---------- ---------- --------------------------------------------

**四、API Key 管理接口**

**4.1 获取API Key列表**

**GET /api/v1/api_keys** 获取当前用户所有API Key

\[\
{\
\"id\": 1,\
\"provider\": \"bailian\",\
\"alias\": \"百炼主力\",\
\"key_mask\": \"sk-\*\*\*xyz\",\
\"model_name\": \"qwen3.8-flash\",\
\"base_url\": null,\
\"is_active\": true,\
\"created_at\": \"2026-09-13T10:00:00.000Z\"\
}\
\]

**4.2 添加API Key**

**POST /api/v1/api_keys** 添加新的API Key

  ------------ ---------- ---------- ----------------------------------------
  **参数**     **类型**   **必填**   **说明**

  provider     String     是         提供商: bailian/qwen/claude

  alias        String     是         自定义别名

  api_key      String     是         API Key明文（Java端AES-256加密后存储）

  model_name   String     是         默认模型名: qwen3.8-flash等

  base_url     String     否         自定义API基础URL
  ------------ ---------- ---------- ----------------------------------------

**4.3 更新API Key**

**PUT /api/v1/api_keys/{id}** 更新API Key信息

可更新 alias, model_name, base_url, is_active 字段。不支持更新 api_key（需删除后重新添加）。

**4.4 删除API Key**

**DELETE /api/v1/api_keys/{id}** 删除API Key

如果该API Key被某个Agent绑定，返回409冲突，需先解除绑定。

**五、Agent 管理接口**

**5.1 获取Agent列表**

**GET /api/v1/agents?page=1&size=20&status=idle** 获取当前用户的Agent列表

查询参数：page(页码), size(每页条数), status(可选状态筛选), include_deleted(是否包含回收站Agent，默认false)

响应 data（分页）：

{\
\"records\": \[\
{\
\"id\": 1,\
\"name\": \"百炼助手\",\
\"role_description\": \"资料检索专家\",\
\"status\": \"idle\",\
\"last_run_at\": \"2026-09-13T09:00:00.000Z\",\
\"is_deleted\": false,\
\"memory_enabled\": true,\
\"created_at\": \"2026-09-10T14:00:00.000Z\"\
}\
\],\
\"total\": 3, \"page\": 1, \"size\": 20\
}

**5.2 获取Agent详情**

**GET /api/v1/agents/{agent_id}** 获取Agent完整配置

{\
\"id\": 1,\
\"name\": \"百炼助手\",\
\"role_description\": \"资料检索专家\",\
\"system_prompt\": \"你是一个资料检索助手\...\",\
\"api_key_id\": 1,\
\"api_key_alias\": \"百炼主力\",\
\"model_name\": \"qwen3.8-flash\",\
\"max_turns\": 20,\
\"memory_enabled\": true,\
\"temperature\": 0.70,\
\"workspace_path\": \"C:/Users/Lenovo/Desktop\",\
\"status\": \"idle\",\
\"last_run_at\": \"2026-09-13T09:00:00.000Z\",\
\"is_deleted\": false,\
\"expire_at\": null,\
\"skills\": \[\
{\"id\": 1, \"skill_code\": \"file_search\", \"name\": \"文件搜索\"},\
{\"id\": 2, \"skill_code\": \"web_search\", \"name\": \"网页搜索\"}\
\],\
\"task_count\": 5,\
\"created_at\": \"2026-09-10T14:00:00.000Z\"\
}

**5.3 创建Agent**

**POST /api/v1/agents** 创建新Agent

  ------------------ --------------- ---------- -----------------------------------
  **参数**           **类型**        **必填**   **说明**

  name               String          是         Agent名称（同一用户下唯一）

  role_description   String          是         身份职能描述

  system_prompt      Text            是         系统提示词

  api_key_id         Long            是         绑定的API Key ID

  model_name         String          否         覆盖API Key默认模型

  max_turns          Integer         否         最大对话轮数，默认20

  memory_enabled     Boolean         否         是否启用记忆，默认true

  temperature        Decimal         否         LLM温度，默认0.70

  workspace_path     String          否         工作区路径

  skill_ids          Array\<Long\>   否         绑定的Skill ID列表
  ------------------ --------------- ---------- -----------------------------------

**5.4 更新Agent**

**PUT /api/v1/agents/{agent_id}** 更新Agent配置

所有字段可选，部分更新。更新后如果Agent正在运行，需要重启Agent才能生效。

**5.5 删除Agent（进回收站）**

**DELETE /api/v1/agents/{agent_id}** 删除Agent（软删除，进回收站）

设置 is_deleted=1, expire_at=NOW()+2天。Agent从列表消失，停止运行，数据保留2天可恢复。

// 响应\
{ \"code\": 200, \"message\": \"Agent已移入回收站，2天后自动清除\", \"data\": { \"expire_at\": \"2026-09-15T10:00:00.000Z\" } }

**5.6 恢复Agent（从回收站）**

**PUT /api/v1/agents/{agent_id}/restore** 从回收站恢复Agent

设置 is_deleted=0, expire_at=NULL。Agent恢复，历史数据可用。

**5.7 获取回收站列表**

**GET /api/v1/agents/trash** 获取回收站中的Agent列表

返回 is_deleted=1 的Agent列表，包含 expire_at 倒计时信息。

**5.8 启动/停止Agent**

**POST /api/v1/agents/{agent_id}/start** 启动Agent运行

**POST /api/v1/agents/{agent_id}/stop** 停止Agent运行

Java调用Python FastAPI接口启动/停止Agent。Agent启动时从Java拉取配置和API Key。

**5.9 获取所有Agent实时状态**

**GET /api/v1/agents/status** 获取所有Agent实时状态（从 Redis 读取，数据源键为 agent:status:{user_id}:{agent_id}，由 Python 写入）

{\
\"agents\": \[\
{\"agent_id\": 1, \"name\": \"百炼助手\", \"status\": \"running\", \"task_id\": 42, \"progress\": 65, \"message\": \"正在搜索文件\...\"},\
{\"agent_id\": 2, \"name\": \"Claude助手\", \"status\": \"idle\", \"task_id\": null, \"progress\": 0, \"message\": \"\"}\
\]\
}

**六、Skill 管理接口**

**6.1 获取内置Skill列表**

**GET /api/v1/skills** 获取所有内置Skill

\[\
{\"id\": 1, \"skill_code\": \"file_search\", \"name\": \"文件搜索\", \"description\": \"搜索指定路径下的文件\", \"phase\": \"P0\", \"is_active\": true},\
{\"id\": 2, \"skill_code\": \"file_read\", \"name\": \"文件读取\", \"description\": \"读取文件内容(PDF/Word/Excel/TXT)\", \"phase\": \"P0\", \"is_active\": true},\
{\"id\": 3, \"skill_code\": \"web_search\", \"name\": \"网页搜索\", \"description\": \"搜索互联网信息\", \"phase\": \"P0\", \"is_active\": true}\
\]

**6.2 获取Skill详情**

**GET /api/v1/skills/{skill_id}** 获取Skill详情含参数定义

{\
\"id\": 1, \"skill_code\": \"file_search\", \"name\": \"文件搜索\",\
\"description\": \"搜索指定路径下的文件\",\
\"parameters\": {\"path\": \"string\", \"pattern\": \"string\", \"recursive\": \"boolean\"},\
\"phase\": \"P0\", \"is_active\": true\
}

**七、任务管理接口**

**7.1 创建任务**

**POST /api/v1/tasks** 创建新任务

  ---------------- ---------- ---------- -----------------------------------
  **参数**         **类型**   **必填**   **说明**

  agent_id         Long       是         执行Agent ID

  input_text       Text       是         用户输入文本

  input_type       String     是         输入方式: text/voice

  command_mode     String     是         命令模式: plan/goal

  workspace_path   String     是         任务工作区路径

  attachments      Array      否         附件列表: \[{type, path/id}\]
  ---------------- ---------- ---------- -----------------------------------

创建前校验：Agent已有任务数 \< 8，否则返回409。Auto模式子任务按父任务算1条，不计入8条限制。

// 响应\
{ \"code\": 200, \"data\": { \"task_id\": 42, \"status\": \"created\", \"created_at\": \"\...\" } }

**7.2 启动任务执行**

**POST /api/v1/tasks/{task_id}/execute** Java通知Python开始执行任务

Java通过HTTP调用Python POST /api/v1/tasks/execute，下发完整任务信息。

**7.3 确认计划（plan模式）**

**POST /api/v1/tasks/{task_id}/confirm** 用户确认Agent生成的执行计划

  ---------------- ---------- ---------- -----------------------------------
  **参数**         **类型**   **必填**   **说明**

  confirmed        Boolean    是         true=确认执行, false=取消

  modified_steps   Array      否         用户修改后的步骤列表（可选）
  ---------------- ---------- ---------- -----------------------------------

**7.4 停止任务**

**POST /api/v1/tasks/{task_id}/stop** 停止正在执行的任务

**7.5 重试任务**

**POST /api/v1/tasks/{task_id}/retry** 重试失败的任务

**7.6 用户输入回复**

**POST /api/v1/tasks/{task_id}/input** 用户对waiting_input状态的Agent提供回复

  ------------ ---------- ---------- -----------------------------------
  **参数**     **类型**   **必填**   **说明**

  content      Text       是         用户回复内容

  input_type   String     是         输入方式: text/voice
  ------------ ---------- ---------- -----------------------------------

**7.7 获取任务列表**

**GET /api/v1/tasks?agent_id=1&page=1&size=20&status=done** 获取任务列表

**7.8 获取任务详情**

**GET /api/v1/tasks/{task_id}** 获取任务详情含步骤列表

{\
\"id\": 42, \"agent_id\": 1, \"title\": \"搜索桌面PDF文件\",\
\"input_text\": \"帮我搜索桌面上的PDF文件\", \"input_type\": \"voice\",\
\"command_mode\": \"plan\", \"status\": \"done\",\
\"workspace_path\": \"C:/Users/Lenovo/Desktop\",\
\"attachments\": null, \"result_summary\": \"找到3个PDF文件\",\
\"error_message\": null, \"retry_count\": 0, \"parent_task_id\": null,\
\"started_at\": \"2026-09-13T10:00:00.000Z\",\
\"completed_at\": \"2026-09-13T10:05:00.000Z\",\
\"steps\": \[\
{\"id\": 1, \"step_order\": 1, \"description\": \"搜索Desktop目录\", \"tool_used\": \"file_search\", \"status\": \"done\", \"duration_ms\": 500},\
{\"id\": 2, \"step_order\": 2, \"description\": \"读取文件内容\", \"tool_used\": \"file_read\", \"status\": \"done\", \"duration_ms\": 2000}\
\]\
}

**八、对话日志接口**

**8.1 获取Agent对话历史**

**GET /api/v1/agents/{agent_id}/conversations?page=1&size=50** 获取Agent历史对话

{\
\"records\": \[\
{\"id\": 1, \"task_id\": 42, \"role\": \"user\", \"content\": \"搜索桌面PDF\", \"created_at\": \"2026-09-13T10:00:00.000Z\"},\
{\"id\": 2, \"task_id\": 42, \"role\": \"assistant\", \"content\": \"我已找到3个PDF文件\", \"created_at\": \"2026-09-13T10:00:05.000Z\", \"metadata\": {\"tool_name\": \"file_search\", \"latency_ms\": 1200}}\
\],\
\"total\": 50, \"page\": 1, \"size\": 50\
}

**8.2 Python回调写入对话日志**

**POST /api/v1/callback/conversations** Python回调Java写入对话日志

  ------------- ---------- ---------- ------------------------------------------------------------
  **参数**      **类型**   **必填**   **说明**

  user_id       Long       是         用户ID

  agent_id      Long       是         Agent ID

  task_id       Long       否         关联任务ID

  role          String     是         角色: user/assistant/system/tool

  content       Text       是         消息内容

  token_count   Integer    否         Token数量

  metadata      Object     否         附加信息: {tool_name, tool_input, tool_output, latency_ms}
  ------------- ---------- ---------- ------------------------------------------------------------

**九、产出管理接口**

**9.1 获取产出列表**

**GET /api/v1/outputs?page=1&size=20&agent_id=1&file_type=pdf** 获取产出文件列表

**9.2 获取产出详情**

**GET /api/v1/outputs/{output_id}** 获取产出文件详情

**9.3 Python回调创建产出记录**

**POST /api/v1/callback/outputs** Agent生成产出文件后回调Java记录

  ----------- ---------- ---------- --------------------------------------------
  **参数**    **类型**   **必填**   **说明**

  user_id     Long       是         用户ID

  agent_id    Long       是         来源Agent

  task_id     Long       否         来源任务

  file_name   String     是         文件名

  file_type   String     是         类型: pdf/word/excel/txt/md/csv/json/image

  file_path   String     是         本地存储路径

  file_size   Long       否         文件大小(字节)
  ----------- ---------- ---------- --------------------------------------------

**9.4 更新产出**

**PUT /api/v1/outputs/{output_id}** 更新产出文件信息

**9.5 删除产出**

**DELETE /api/v1/outputs/{output_id}** 删除产出文件（软删除）

**十、消息通知接口**

**10.1 获取通知列表**

**GET /api/v1/notifications?page=1&size=20&type=agent_error&is_read=false** 获取通知列表

**10.2 标记通知已读**

**PUT /api/v1/notifications/{id}/read** 标记单条通知已读

**10.3 全部标记已读**

**PUT /api/v1/notifications/read-all** 标记所有未读通知为已读

**10.4 获取未读数量**

**GET /api/v1/notifications/unread-count** 获取未读通知数量

{ \"code\": 200, \"data\": { \"count\": 3 } }

**10.5 Python回调发送通知**

**POST /api/v1/callback/notifications** Python回调Java发送通知

  ---------- ---------- ---------- -------------------------------------------
  **参数**   **类型**   **必填**   **说明**

  user_id    Long       是         接收用户ID

  type       String     是         类型: agent_error/task_done/waiting_input

  title      String     是         通知标题

  content    Text       是         通知内容

  agent_id   Long       否         关联Agent

  task_id    Long       否         关联任务
  ---------- ---------- ---------- -------------------------------------------

**十一、记忆系统接口**

**11.1 获取全局长期记忆列表**

**GET /api/v1/memories/global?category=preference&page=1&size=20** 获取用户全局记忆

{\
\"records\": \[\
{\"id\": 1, \"category\": \"preference\", \"content\": \"用户喜欢用Markdown格式\", \"source\": \"manual\", \"created_at\": \"\...\"},\
{\"id\": 2, \"category\": \"personal_info\", \"content\": \"用户职业是程序员\", \"source\": \"ai_extracted\", \"created_at\": \"\...\"}\
\],\
\"total\": 5, \"page\": 1, \"size\": 20\
}

**11.2 添加全局记忆**

**POST /api/v1/memories/global** 用户手动添加全局记忆

  ---------- ---------- ---------- -----------------------------------------------------
  **参数**   **类型**   **必填**   **说明**

  category   String     是         分类: preference/personal_info/habit/special_memory

  content    Text       是         记忆内容
  ---------- ---------- ---------- -----------------------------------------------------

**11.3 修改全局记忆**

**PUT /api/v1/memories/global/{id}** 修改全局记忆内容

**11.4 删除全局记忆**

**DELETE /api/v1/memories/global/{id}** 删除全局记忆（仅用户可删）

**11.5 获取Agent私有记忆列表**

**GET /api/v1/agents/{agent_id}/memories** 获取Agent私有长期记忆（Java 侧只做读取与软删除，写入由 Python 直连 MySQL 完成，Java 不参与写入）

**11.6 删除Agent私有记忆**

**DELETE /api/v1/agents/{agent_id}/memories/{memory_id}** 删除Agent私有记忆（Java 侧只做读取与软删除，写入由 Python 直连 MySQL 完成，Java 不参与写入）

**11.7 Python回调写入全局记忆**

**POST /api/v1/callback/memories** AI提取记忆后回调Java写入

**十二、Python(FastAPI) 内部接口**

**12.1 Java-\>Python 任务执行**

**POST http://localhost:8000/api/v1/tasks/execute** Java下发任务到Python执行

  ---------------- ---------- ---------- -----------------------------------
  **参数**         **类型**   **必填**   **说明**

  task_id          Long       是         任务ID

  agent_id         Long       是         Agent ID

  agent_config     Object     是         Agent完整配置

  input_text       Text       是         用户输入

  command_mode     String     是         plan/goal

  workspace_path   String     是         工作区路径
  ---------------- ---------- ---------- -----------------------------------

**12.2 Java-\>Python 停止任务**

**POST http://localhost:8000/api/v1/tasks/{task_id}/stop** 停止指定任务

**12.3 Java-\>Python 启动Agent**

**POST http://localhost:8000/api/v1/agents/{agent_id}/start** 启动Agent

**12.4 Java-\>Python 停止Agent**

**POST http://localhost:8000/api/v1/agents/{agent_id}/stop** 停止Agent

**12.5 Java-\>Python 用户输入回复**

**POST http://localhost:8000/api/v1/tasks/{task_id}/input** 转发用户回复给Python

  ------------ ---------- ---------- -----------------------------------
  **参数**     **类型**   **必填**   **说明**

  content      Text       是         用户回复内容

  input_type   String     是         text/voice
  ------------ ---------- ---------- -----------------------------------

**12.6 （本项已删除）**

**（本项已删除：Agent 实时状态由 Java 直连 Redis 读取，见 5.9）**

**十三、WebSocket 事件定义**

WebSocket连接: ws://localhost:8000/ws/agent_status?token={JWT_TOKEN}

详细消息格式参见通信协议设计文档第三章。以下为事件速查表：

  ---------------------- -------------------- ----------------------------- ---------------------------
  **type**               **方向**             **触发场景**                  **前端处理**

  agent_status           Python-\>Vue         Agent状态变更                 更新Agent列表状态

  task_progress          Python-\>Vue         任务执行进度更新              更新任务进度条

  conversation_message   Python-\>Vue         Agent产生新的对话消息         在Agent详情页添加消息气泡

  notification           Python-\>Vue         系统通知                      消息中心红点+1

  plan_review            Python-\>Vue         plan模式下Agent生成执行计划   弹出计划确认界面

  tts_request            Python-\>Vue(可选)   TTS播报请求                   前端播放语音
  ---------------------- -------------------- ----------------------------- ---------------------------

**十四、全局搜索接口**

**14.1 全局搜索**

**GET /api/v1/search?q=关键词&type=all&page=1&size=20** 全局搜索

{ \"outputs\": \[\...\], \"tasks\": \[\...\], \"conversations\": \[\...\], \"skills\": \[\...\] }

**十五、Python-\>Java 回调接口汇总**

以下接口由 Java SpringBoot 提供，Python FastAPI 调用。请求头需携带 X-Internal-Key 共享密钥。本节所有接口统一挂载在 /api/v1/callback/\*\* 下，由 X-Internal-Key 拦截器鉴权，与用户侧 JWT 通道分离。

  -------------- ---------- ----------------------------------------- ------------------------------- -------------------
  **接口**       **方法**   **路径**                                  **触发时机**                    **写入表**

  回调任务状态   PUT        /api/v1/callback/tasks/{task_id}/status   任务状态变更时                  tasks

  回调对话日志   POST       /api/v1/callback/conversations            Agent产生每条对话消息时         conversation_logs

  回调任务步骤   POST       /api/v1/callback/tasks/{task_id}/steps    Agent完成一个执行步骤时         task_steps

  回调产出文件   POST       /api/v1/callback/outputs                  Agent生成产出文件时             outputs

  发送通知       POST       /api/v1/callback/notifications            Agent报错/任务完成/需要输入时   notifications

  回调全局记忆   POST       /api/v1/callback/memories                 AI从对话中提取用户记忆时        global_memories
  -------------- ---------- ----------------------------------------- ------------------------------- -------------------

**十六、已确认项（2026-09-28 定）**

  -------- -------------------- ------------------- --------------------------------------------------------------------------------------------------------
  **\#**   **确认结果**         **当前方案**        **需决策内容**

  1        验证码发送服务       未选定              短信走阿里云短信服务，邮件走 QQ 邮箱 SMTP（授权码方式）；均由 Java 服务端直连，凭证只从环境变量读取。

  2        验证码位数           6位数字             6 位纯数字。配合 5 分钟过期、一次性核销、累计 5 次失败即作废与发送频次限流，暴力枚举不可行。

  3        每天验证码上限       5次/target/场景     区分场景（register / login / reset_password / bind_email），每个场景每人每天各 5 次。

  4        手机号格式校验范围   中国大陆11位(+86)   只做中国大陆手机号（+86）：phone_code 固定 +86，暂不开放国际区号。

  5        验证码返回方式       直接JSON返回        不保留。接口一律只返回「已发送」，不回显验证码；联调期从服务端日志与测试库读取，避免调试口被带上生产。
  -------- -------------------- ------------------- --------------------------------------------------------------------------------------------------------
