> **【L3 历史归档 · 已过期，仅供追溯】**
> 本文件是对应 `.docx` 的自动转换副本，**不作为开发依据**。
> 其中的表名、API 路径、阶段归属、沙箱方案、硬件范围等多处已被后续决策推翻。
> 现行唯一真源见 `doc/文档索引与效力等级.md` 的 L1 清单，冲突时以 `doc/架构决策记录.md` 为准。
> 逐条过期项见 `doc/多Agent执行计划.md` 第零章 B6 / B7。

---
**Agent 配置数据模型**

Verbot 沃博特 - 多智能体桌面AI协作助手系统

文档版本：v1.0 \| 更新日期：2026-09-21 \| 阶段：P0 产品设计

**一、概述**

本文档定义 Verbot 中 Agent 的核心配置数据模型。Agent 配置是连接 Java 后端和 Python AI 核心的桥梁：Java 负责存储和管理配置（CRUD），Python 在 Agent 启动时从 Java 拉取完整配置用于 LLM 调用和 Skill 执行。

**二、Agent 配置总览**

一个完整的 Agent 配置包含以下五大模块：

  ------------- ------------------------------ ----------------- ----------------------------------------------
  **模块**      **对应数据表**                 **数据量**        **说明**

  基础配置      agent_configs                  1行/Agent         名称、角色、状态、模型参数、工作区等核心字段

  提示词配置    agent_configs.system_prompt    1个长文本/Agent   系统提示词，定义Agent的角色和行为

  Skill绑定     agent_skills                   N行/Agent         Agent绑定的Skill列表，N \>= 0

  API Key绑定   agent_configs.api_key_id       外键引用          引用 api_keys 表，决定Agent使用的LLM模型

  工作区配置    agent_configs.workspace_path   1个路径/Agent     Agent可操作的文件目录路径
  ------------- ------------------------------ ----------------- ----------------------------------------------

**三、基础配置字段详解**

**3.1 agent_configs 表核心字段**

  ------------------ --------------- ---------- ---------------- ------------------------------------
  **字段名**         **类型**        **必填**   **来源**         **说明**

  id                 Long            是         自增主键         Agent唯一标识

  user_id            Long            是         外键(users)      所属用户ID，用于数据隔离

  name               VARCHAR(50)     是         用户输入         Agent名称，同一用户下唯一

  role_description   VARCHAR(500)    是         用户输入         身份职能描述，如\"资料检索专家\"

  system_prompt      TEXT            是         用户输入         系统提示词，详见第四章

  api_key_id         Long            是         外键(api_keys)   绑定的API Key，决定使用的LLM模型

  model_name         VARCHAR(50)     否         用户选择         模型名，不填则使用API Key默认模型

  max_turns          INT             是         默认20           最大对话轮数，防止无限循环

  memory_enabled     TINYINT(1)      是         默认1            是否启用长期记忆功能

  temperature        DECIMAL(3,2)    是         默认0.70         LLM温度参数，0.0-2.0

  workspace_path     VARCHAR(1024)   是         用户设定         Agent工作区路径，L1白名单基准

  status             VARCHAR(20)     是         Java管理         idle/running/waiting_input/error

  is_deleted         TINYINT(1)      是         默认0            0=正常 1=回收站

  expire_at          DATETIME        否         删除时设置       回收站过期时间，is_deleted=1时生效

  created_at         DATETIME        是         自动             创建时间

  updated_at         DATETIME        是         自动             更新时间
  ------------------ --------------- ---------- ---------------- ------------------------------------

**3.2 API Key 关联字段**

  --------------------------- -------------- --------------------------------------
  **字段名**                  **类型**       **说明**

  api_key_id(agent_configs)   Long FK        引用 api_keys.id，Agent绑定的API Key

  provider(api_keys)          VARCHAR(20)    LLM提供商: bailian/qwen/claude

  model_name(api_keys)        VARCHAR(50)    默认模型名，agent_configs可覆盖

  api_key(api_keys,加密)      VARCHAR(512)   AES-256-GCM加密存储，Java管理

  is_active(api_keys)         TINYINT(1)     API Key是否有效
  --------------------------- -------------- --------------------------------------

**3.3 Skill 绑定字段**

  ------------------------ -------------- --------------------------------------
  **字段名**               **类型**       **说明**

  agent_id(agent_skills)   Long FK        引用 agent_configs.id

  skill_id(agent_skills)   Long FK        引用 skills.id

  skill_code(skills)       VARCHAR(30)    Skill代码,如 file_search, 区分大小写

  skill_name(skills)       VARCHAR(100)   Skill名称,如\"文件搜索\"

  parameters(skills)       JSON           Skill参数定义

  phase(skills)            VARCHAR(10)    引入阶段: P0/P1/P2/P3
  ------------------------ -------------- --------------------------------------

**四、系统提示词(Sytem Prompt)设计**

**4.1 提示词模板结构**

Agent 的 system_prompt 由三部分组成，最终拼接后传给 LLM：

  -------------- ---------------------------- -------------- -------------------------------------------------------
  **组成部分**   **来源**                     **长度范围**   **说明**

  固定前缀       系统内置                     \~200字符      定义Verbot的基本规则：你是谁、你能做什么、安全规则

  角色定义       用户填写(role_description)   \~100字符      用户定义的Agent身份和职能，如\"你是一个资料检索专家\"

  自定义提示词   用户填写(system_prompt)      0\~4000字符    用户补充的行为指令、约束条件、工作流程
  -------------- ---------------------------- -------------- -------------------------------------------------------

**4.2 固定前缀内容**

以下固定前缀在每个Agent的system_prompt中自动注入，用户不可修改：

你是一个运行在 Verbot 桌面AI助手系统中的智能体。 - 你能使用各种工具（Skill）来帮助用户完成任务，如文件搜索、文件读取等。 - 所有文件操作限制在用户设定的工作区路径内，请勿尝试读取工作区外的文件。 - 当需要用户输入或确认时，请等待用户回复。 - 优先使用用户语言回复用户。

**4.3 角色定义编写建议**

用户在创建 Agent 时填写 role_description 字段，建议遵循以下模板：

  -------------- ---------------------------- ----------------------------
  **模板元素**   **示例**                     **说明**

  身份           资料检索专家                 Agent的核心身份，1-2个词

  职能           帮助用户搜索和整理文件资料   核心职责，一句话描述

  专长           擅长处理PDF和Word文档        擅长的领域或技能

  行为约束       以简洁的列表格式输出结果     用户期望的回复风格
  -------------- ---------------------------- ----------------------------

完整示例：\"你是一个代码审查专家，专门负责检查Java SpringBoot项目的代码质量。你擅长发现潜在的内存泄漏和并发问题。请使用Markdown格式输出审查结果，并给出改进建议。\"

**4.4 最终拼接逻辑（Python端实现）**

\# Python 端提示词拼接伪代码 def build_system_prompt(agent_config: dict) -\> str: fixed_prefix = load_fixed_prefix() \# 从配置文件中加载 role_desc = agent_config\[\'role_description\'\] custom_prompt = agent_config\[\'system_prompt\'\] \# 拼接顺序：固定前缀 \> 角色定义 \> 自定义提示词 full_prompt = f\"{fixed_prefix}\\n\\n## 角色定义\\n{role_desc}\\n\\n## 行为指令\\n{custom_prompt}\" return full_prompt

**五、Python 端 Agent 运行态配置**

**5.1 Python 启动 Agent 时拉取的完整配置**

当 Java 通知 Python 启动 Agent 时，Java 通过 HTTP 将以下完整配置下发给 Python：

{ \"agent_id\": 1, \"name\": \"百炼助手\", \"role_description\": \"资料检索专家\", \"system_prompt\": \"\...完整的system_prompt\...\", \"api_key_info\": { \"provider\": \"bailian\", \"api_key\": \"sk-xxxxxxxxxxxxxxxx\", // 解密后的明文Key \"model_name\": \"qwen3.8-flash\", \"base_url\": null }, \"llm_params\": { \"max_turns\": 20, \"temperature\": 0.7 }, \"workspace_path\": \"C:/Users/Lenovo/Desktop\", \"memory_enabled\": true, \"user_id\": 1, \"skills\": \[ { \"skill_code\": \"file_search\", \"parameters\": {\"path\": \"string\", \"pattern\": \"string\"} }, { \"skill_code\": \"file_read\", \"parameters\": {\"file_path\": \"string\"} } \] }

**5.2 Python Agent 生命周期中的配置使用**

  -------------- ------------------------------------------------ -----------------------------------------------------
  **阶段**       **动作**                                         **说明**

  Agent启动      Java POST /api/v1/agents/{id}/start -\> Python   Java下发完整配置JSON，Python存储在内存Agent对象中

  LLM调用        Python使用 api_key_info 调用LLM API              API Key仅存在于Python进程内存，不发回Java

  Skill执行      Python根据技能列表调用对应工具                   Skill参数校验通过后才执行

  对话轮次计数   Python每次LLM调用后 max_turns - 1                max_turns \<= 0时Agent停止回复，等待创建新任务

  Agent停止      Java POST /api/v1/agents/{id}/stop -\> Python    Python销毁Agent对象，清除内存中的API Key

  配置更新       用户修改配置 -\> Java通知Python                  重新下发完整配置，热更新（仅对idle状态的Agent有效）
  -------------- ------------------------------------------------ -----------------------------------------------------

**六、记忆配置**

**6.1 记忆开关对 Agent 行为的影响**

  -------------- ------------------------------- ----------------------------
  **配置**       **memory_enabled=true**         **memory_enabled=false**

  对话上下文     保留最近20轮对话历史            仅保留当前任务内的对话

  长期记忆       Agent可读取和写入长期记忆       不加载长期记忆

  记忆提取       AI自动从对话中提取用户偏好      不提取记忆

  跨任务回忆     Agent可回忆用户过去的行为习惯   无跨任务记忆
  -------------- ------------------------------- ----------------------------

**6.2 记忆相关数据模型**

  ------------------------- --------------------------- --------------------------------------
  **表/Collection**         **关联Agent方式**           **说明**

  global_memories (MySQL)   user_id 关联                全局长期记忆，当前用户所有Agent可读

  agent_memories (MySQL)    user_id + agent_id          Agent私有长期记忆

  memory_vectors (MySQL)    user_id + agent_id          向量化记忆的元数据（ChromaDB的索引）

  ChromaDB Collection       user\_{uid}\_agent\_{aid}   向量化记忆的实际向量数据
  ------------------------- --------------------------- --------------------------------------

**七、Agent 状态机**

**7.1 状态定义**

  ---------- --------------- ------------------------------- ----------------------------------
  **状态**   **值**          **说明**                        **可迁移到**

  空闲       idle            Agent未执行任务，等待用户输入   running

  执行中     running         Agent正在执行任务               idle, waiting_input, error, done

  等待输入   waiting_input   Agent需要用户提供信息或确认     running

  错误       error           Agent执行过程中出错             idle(重试后进入running)

  完成       done            任务执行完成                    idle
  ---------- --------------- ------------------------------- ----------------------------------

**7.2 状态迁移图**

idle \--\[用户创建任务\]\--\> running \--\[遇到问题\]\--\> waiting_input \--\[用户回复\]\--\> running

running \--\[执行完成\]\--\> done \--\[自动/手动\]\--\> idle

running \--\[执行出错\]\--\> error \--\[重试\]\--\> running

running \--\[用户停止\]\--\> idle

running \--\[agent.stop()\]\--\> error (转为不可用状态)

**7.3 状态存储策略**

  -------------------------------- ---------------- --------------------------- ---------------------------------
  **存储位置**                     **更新时机**     **读取方**                  **说明**

  MySQL agent_configs.status       Agent启停时      Java (CRUD)                 持久化记录，重启后恢复

  Redis agent:status:{uid}:{aid}   状态每次变化时   Python(写) / Java+Vue(读)   实时状态缓存，WebSocket推送基准

  WebSocket推送                    状态每次变化时   Python(推) / Vue(收)        前端实时更新Agent列表状态
  -------------------------------- ---------------- --------------------------- ---------------------------------

**八、Agent 配置的 CRUD 操作映射**

  ----------- --------------------- --------------------------------- ---------------------------------------------
  **操作**    **前端按钮/动作**     **Java接口**                      **Python影响**

  创建Agent   智能体管理 -\> 新建   POST /api/v1/agents               无影响，Python仅运行时读取

  编辑Agent   智能体管理 -\> 编辑   PUT /api/v1/agents/{id}           Agent正在运行时不生效，需重启Agent

  启动Agent   Agent列表 -\> 启动    POST /api/v1/agents/{id}/start    Java下发配置到Python，Python启动LLM连接循环

  停止Agent   Agent列表 -\> 停止    POST /api/v1/agents/{id}/stop     Python终止Agent循环，清除内存API Key

  删除Agent   Agent列表 -\> 删除    DELETE /api/v1/agents/{id}        Python停止Agent(如运行中)，清理Redis缓存

  恢复Agent   回收站 -\> 恢复       PUT /api/v1/agents/{id}/restore   仅MySQL操作，Python下次启动时读取最新配置
  ----------- --------------------- --------------------------------- ---------------------------------------------
