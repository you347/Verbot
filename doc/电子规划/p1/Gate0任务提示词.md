# Gate 0 · 七份可直接投喂的任务提示词

| 项目 | 内容 |
|---|---|
| 版本 | v1.1 |
| 制定日期 | 2026-10-01 |
| 最近更新 | 2026-10-01（新增 **G0-7 本地语音通道（SenseVoice-Small 独立服务）**；G0-5 的「本地兜底」改为双通道口径；G0-2 改按【本机 MySQL】口径并标注其 (a) 部分已实测通过；附录 A/B/C 同步扩容。G0-7 补记：模型定为 **`iic/SenseVoiceSmall`**、官方 **`funasr-server`** 自带 OpenAI 兼容端点（默认 8000 须覆盖）、权重约 940MB、输出标签须清理；**权重已预下载**（路径见该卡）；实测本机 conda = **Anaconda Desktop 自带的 micromamba 2.8.0**（**不在 PATH**，且已有一个须先删后建的旧 `verbot` 环境），已写入 **G0-6 与 G0-7** 的陷阱；**G0-7 按人要求改走 GPU**（须装 CUDA 版 torch，见该卡）） |
| 效力等级 | **L2**（P1 阶段的派工附件，见 `doc/文档索引与效力等级.md`） |
| 上游依据 | `架构决策记录.md` **v1.7**（D1-D40）、`多Agent执行计划.md` **v2.1** 第二章、`安全沙箱设计.md` v2.0、`P1落地设计.md` **v1.1** |
| 用途 | 七段提示词**逐字复制**投喂给智能体，执行 Gate 0 的 G0-1 ~ G0-7 |

---

## 使用说明

1. **每段提示词都是自包含的**，可以单独复制给一个智能体，不需要额外补充上下文。
   但仍需保证该智能体能读到仓库文件（提示词里引用的路径都是仓库内真实路径）。
2. **执行顺序**：G0-5 与 G0-1 可以立刻并行启动（互不依赖）；G0-6 依赖 G0-5 的模型结论；
   **G0-7 依赖 G0-6 之后的独立环境决策，但可与 G0-2/G0-3/G0-4 并行**；
   G0-2 依赖 **本机 MySQL 与 Docker 的 Redis 就绪**；G0-3 依赖 G0-5 的 `enable_search` 结论；
   G0-4 可全程并行。推荐顺序见文末「附录 C 执行时序」。
3. **G0-5 是全项目最高风险项**，必须最先启动。它已经查出一个可能推翻语音选型的疑点（见该节开头的红色警告）。
4. **G0-7 由 ADR v1.7 的 D40 新增**：本地语音通道由 faster-whisper 改为
   **SenseVoice-Small 独立 HTTP 服务**，主 `environment.yml` 不得引入 `funasr`/`torch`。
   它与 G0-5 共同决定「云端通道 / 本地通道谁是主」。
5. 提示词中的「上报条件」是硬约束：智能体命中任一条**必须停下**，不得自行决定。
   这是防止多智能体各自假设、互相冲突的唯一有效手段。
6. 每个智能体完成后应产出一份**执行报告**（提示词末尾有格式要求），汇总到
   `doc/电子规划/p1/gate0-报告/` 下，供 Gate 0 出口评审使用。
7. **七张卡的独立投喂文件**已导出到 `doc/电子规划/p1/gate0-提示词/G0-1.md` ~ `G0-7.md`，
   可逐个复制给 code 模式。它们是**派生副本**：**以本文件为唯一权威**。
   若两者不一致，说明导出已过期 —— 请改本文件后重新导出，
   **不要反向修改独立文件**（否则两处内容会悄悄分叉）。

---

## G0-1 · 修复 Java 依赖版本并首次编译

````markdown
【任务编号】G0-1
【智能体角色】AG-INFRA（环境与数据）
【驱动者】成员 C

【任务目标】
让 backend-java 第一次真正编译通过并可启动。这是 Java 侧全线开工的硬阻塞——
该工程自 P0 起从未执行过 mvn compile，且 pom.xml 里有一个已确认错误的依赖版本号，
以及一个【缺失的必需依赖】。

【权威依据】（冲突时按此优先级裁决，不得自行选择）
1. doc/架构决策记录.md v1.7 —— §2 技术栈与版本锁定、§3 服务拓扑与端口、D8/D39、§13 已知风险
2. doc/文档索引与效力等级.md —— L1/L2/L3 效力分级
3. doc/多Agent执行计划.md v2.1 —— §1.4 通用交付规范、§2.2 G0-1
4. backend-java/pom.xml 现有内容

【已核实的事实，直接采用，不要再查证】
- Spring Boot 4.0.8 与 JDK 21（Temurin LTS）是已核实的正确组合，不得更改。
- sa-token-spring-boot4-starter 版本 1.46.0 是【正确的】：Sa-Token 自 v1.45.0 起适配
  SpringBoot4，1.46.0 为当前最新（2026-08-19 发布）。
- springdoc-openapi-starter-webmvc-ui 版本 3.1.1 是【正确的】：springdoc v3.x 支持
  Spring Boot v4。
- mybatis-plus-spring-boot4-starter 版本 3.5.9 是【错误的】：MyBatis-Plus 官方安装文档
  给出的 spring-boot4 starter 版本是 3.5.17。3.5.9 早于该 starter 的存在，
  极可能导致依赖解析失败或编译失败。
- pom.xml 中【没有 spring-boot-starter-mail】（已于 2026-10-01 实际检索确认）。
  而 ADR D38 把「QQ 邮箱 SMTP 通道」排在 P1，P1 Wave 1 的 T4 任务卡需要它。
  T4 被明确禁止修改 pom.xml（只能上报），若此处不补，T4 会在其第 12 步卡死，
  形成流程死锁。因此【本任务负责补上这个依赖】。
- 健康检查接口是 GET http://localhost:8080/health（注意：不带 /api/v1 前缀），
  由 com.verbot.common.web.HealthController 提供，已在 SaTokenConfig 中放行免鉴权。

【可写路径】（越界即停，不得写入任何其他位置）
- backend-java/pom.xml
- doc/电子规划/p1/gate0-报告/G0-1-报告.md（新建，执行报告）

【禁止改动】
- 不得修改 spring-boot-starter-parent 的 4.0.8 与 <java.version>21</java.version>
- 不得修改 backend-java/src/main/java/com/verbot/common/** 下任何文件
- 不得修改 backend-java/src/main/java/com/verbot/auth/** 下任何文件
  （唯一例外见下方【动作】第 5 步，且仅限 Javadoc 注释文字）
- 不得修改 application.yml / application-dev.yml 的端口、Jackson 命名策略、Sa-Token 配置
- 不得为了让编译通过而删除依赖、注释掉代码、或降低 Java 版本
- 不得引入 ADR §2 技术栈表之外的新依赖

【已知陷阱】（这些是已查明的坑，务必避开）
1. Spring Boot 4 换代为 Jakarta EE 11（Tomcat 11 + Hibernate ORM 7）。网上绝大多数教程
   仍是 Boot 3 写法。若编译报 package 不存在，先检查是否误用了 javax.* 而非 jakarta.*。
   ADR §13 明确把这条列为 B 的主要风险。
2. Boot 4 的 Web starter 名为 spring-boot-starter-webmvc（不是 Boot 3 的
   spring-boot-starter-web）。pom.xml 里已经是正确的 webmvc，不要"修正"成 web。
3. MyBatis-Plus 面向 Boot 4 的 artifactId 固定为 mybatis-plus-spring-boot4-starter
   （不是 mybatis-plus-boot-starter）。pom.xml 里已正确，不要改 artifactId，只改 version。
4. 若 Maven 仓库拉不到 3.5.17，不要擅自换成别的版本号——上报，由人确认当前可用版本。
5. backend-java/src/main/java/com/verbot/common/web/HealthController.java 的 Javadoc 里
   引用了一个【不存在的文档】scaffold_spec.md §11。该文件在 common/ 下属禁止改动区，
   本任务只允许修改这一行 Javadoc 注释文字，把它改为引用
   「ADR §3 服务拓扑；README.md 验证清单」，【不得改动任何代码逻辑】。

【动作】（按顺序执行，每步做完再进行下一步）
1. 读取 backend-java/pom.xml 全文，定位 <properties> 段（约第 50-72 行）里三个带
   TODO(版本核对) 注释的版本属性。
2. 把 <mybatis-plus.version>3.5.9</mybatis-plus.version> 改为 3.5.17。
3. 确认 <sa-token.version>1.46.0</sa-token.version> 与
   <springdoc.version>3.1.1</springdoc.version> 保持不变，
   并删除这三处的 TODO(版本核对) 注释文字，改为注明「已于 2026-10-01 核实」及依据。
4. 【新增依赖】在 <dependencies> 段加入 spring-boot-starter-mail：
       <dependency>
           <groupId>org.springframework.boot</groupId>
           <artifactId>spring-boot-starter-mail</artifactId>
       </dependency>
   【不要写 <version>】——由 spring-boot-starter-parent 4.0.8 的 BOM 统一管理，
   写死版本反而可能与 BOM 冲突。位置放在 spring-boot-starter-data-redis 之后、
   与其他 starter 保持同样的缩进与注释风格，并加一行注释说明用途：
   「QQ 邮箱 SMTP 验证码通道（ADR D38：邮箱通道 P1，短信通道 P3）」。
   加完执行 mvn -q dependency:tree 确认它被正确解析，并记录解析出的实际版本号
   （T4 的实现需要知道用的是哪个版本的 Jakarta Mail）。
5. 执行 mvn -q -f backend-java/pom.xml compile，完整记录输出。
   - 若成功：进入第 7 步。
   - 若失败：先判断是否为 jakarta.* 包名问题（陷阱 1）；再判断是否为依赖解析失败
     （则回到第 2 步核对版本号是否可拉取）。逐个报错逐个解决，每次只改一处，
     改完重新编译。不得一次性大改。
6. 按【已知陷阱】第 5 条修改 HealthController.java 的那一行 Javadoc。
7. 执行 mvn -f backend-java/pom.xml spring-boot:run 启动服务（后台运行），
   等待启动完成后请求 GET http://localhost:8080/health，记录完整响应体。
   验证完必须停止该进程，不要留驻。
8. 检查启动日志中是否有 MyBatis-Plus / Sa-Token / springdoc / Mail 的初始化告警或报错。
   注意：此时 MySQL 与 Redis 可能尚未启动（G0-2 负责），若因连不上数据库而启动失败，
   这【不算本任务失败】——记录该现象并说明，改为只验证 mvn compile 与
   mvn -q package -DskipTests 能通过即可。
   另需注意：加了 mail starter 后，若 application.yml 里没有任何 spring.mail.* 配置，
   Spring Boot 的 MailSenderAutoConfiguration 可能因缺少 host 而【不创建 Bean】
   （通常是静默跳过，不会导致启动失败），也可能因 T4 尚未写发信代码而无影响。
   若出现启动失败且原因指向 mail 自动配置，记录完整报错并上报——
   【不要】为了让它启动而在 application.yml 里填假的 SMTP 配置。
9. 撰写执行报告到 doc/电子规划/p1/gate0-报告/G0-1-报告.md。

【验收标准】（全部满足才算完成，逐条给出证据）
- [ ] pom.xml 中 mybatis-plus.version 的值为 3.5.17
- [ ] pom.xml 中已新增 spring-boot-starter-mail，且【未写死 version】（由 BOM 管理），
      附 mvn dependency:tree 中该依赖的解析结果与实际版本号
- [ ] pom.xml 中不再残留任何 TODO(版本核对) 字样
- [ ] sa-token.version 仍为 1.46.0，springdoc.version 仍为 3.1.1（未被误改）
- [ ] spring-boot-starter-parent 仍为 4.0.8，java.version 仍为 21（未被误改）
- [ ] 除 mybatis-plus 版本修正与 spring-boot-starter-mail 新增外，
      pom.xml 【无其他任何改动】（附 git diff 证明）
- [ ] mvn compile 退出码为 0，附最后 20 行输出
- [ ] mvn package -DskipTests 退出码为 0
- [ ] 若数据库可用：GET http://localhost:8080/health 返回 {code, message, data} 结构
      且 data.status 为 "UP"，附完整响应 JSON
- [ ] 若数据库不可用：明确说明，并附 compile 与 package 的成功证据
- [ ] HealthController.java 的 diff 只有 Javadoc 注释文字变化，无任何代码逻辑变化
      （附 git diff 输出）
- [ ] common/ 与 auth/ 下除上述 HealthController.java 的注释外，无其他任何文件被修改
      （附 git status 输出）
- [ ] 报告含「给 T4 的移交说明」：mail starter 的实际版本、Jakarta Mail 的包名形态、
      以及 application.yml 需要补哪些 spring.mail.* 配置项

【上报条件】（命中任一条立即停止并上报，不得自行决定）
- Maven 中央仓库拉不到 mybatis-plus-spring-boot4-starter:3.5.17
- 编译错误指向 common/ 或 auth/ 下的代码逻辑（而非 jakarta 包名或版本号问题）
- 需要新增 pom.xml 中不存在的依赖才能编译通过
- 需要修改 application.yml 才能让服务启动
- 发现本文【已核实的事实】与仓库实际情况不符

【执行报告格式】（写入 doc/电子规划/p1/gate0-报告/G0-1-报告.md）
# G0-1 执行报告
## 一、结论（通过 / 部分通过 / 失败）
## 二、改动清单（文件 → 具体改了什么 → 为什么）
## 三、验收逐条对照（每条附实际命令与输出片段）
## 四、遇到的问题与解决方式
## 五、遗留问题与需人确认事项
## 六、给 T4 的移交说明（mail starter 版本、Jakarta Mail 包名、需补的 spring.mail.* 配置项）
## 七、git diff / git status 原始输出
````

---

## G0-2 · 真实导入数据库并冻结工具清单

````markdown
【任务编号】G0-2
【智能体角色】AG-INFRA（环境与数据）
【驱动者】成员 C

【任务目标】
两件互相独立的事，都要做完：
(a) 让 schema.sql 与 seed.sql 在真实 MySQL 8.0 上跑通，并把校验固化为可重复脚本。
    【2026-10-01 更新：这一步已由规划方在本机 MySQL 8.0.46 上实际执行过一次并成功】
    实测：17 表（全部 InnoDB / utf8mb4_unicode_ci）、28 条外键、8 个 JSON 列、
    0 视图 / 0 触发器、skills 6 行、users 0 行；并已落盘复现脚本 `scripts/import-db.ps1`。
    因此第 (a) 部分从「首次导入」降级为「独立复验」：跑 `scripts/verify-db.ps1` 把校验项
    完整走一遍、确认结论可复现、把实际输出记进报告即可。
(b) 冻结内置工具清单，消除 seed.sql 与 tools/registry.py 之间三处互斥的 phase 标注。
    **这是本任务的主要工作量**：当前 skills 表只有 6 条，缺 `file_write` 与 `shell_exec`；
    且 `file_search` / `file_read` / `web_search` 的 phase 仍是 P0、`code_exec` 仍是 P1，
    需按 §4.8 冻结表改成 **8 条**（6 条 P1 可用 + 2 条 P2 门禁）。

【权威依据】
1. doc/架构决策记录.md **v1.7** —— D5 命名规范、D15 沙箱阶段、D16 产出落盘、D36 P1 工具范围、
   **D40 与 §15 第 24 条（本机 MySQL 为 P1 唯一数据源）**、§6 数据归属与 Redis 键规范、
   §15 第 4/6/7/13 条
2. doc/电子规划/p1/P1落地设计.md —— §4.8「工具清单一致性」冻结表（这是本任务的直接依据）
3. doc/安全沙箱设计.md v2.0 —— §3.1 三处白名单根、§3.4 工具门禁
4. database/schema.sql、database/seed.sql、scripts/import-db.ps1、scripts/dev.ps1、
   scripts/docker-compose.yml

【已核实的事实】
- schema.sql 含 17 张表，表名全部 snake_case：users、verification_codes、api_keys、
  user_settings、agent_configs、skills、agent_skills、tasks、task_steps、task_snapshots、
  conversation_logs、outputs、notifications、global_memories、agent_memories、
  memory_vectors、system_logs。
- 【数据库已实跑通过】2026-10-01 在本机 MySQL **8.0.46** 上执行 schema.sql + seed.sql 成功。
  静态校验阶段担心的 DDL 语法问题**未出现**。此结论已写入 ADR v1.7 §15，原「未在真实
  MySQL 上执行过」的风险条目**已关闭**。
- 【数据源已定为本机 MySQL】ADR v1.7 §15 第 24 条：本机安装的 MySQL 8.0 是 P1【唯一数据源】，
  3306 由 `mysqld` 常驻占用。`scripts/docker-compose.yml` 的 `mysql` 服务已移入
  `profiles: ["docker-mysql"]`，`docker compose up -d` **默认不启动它**，只拉起 Redis。
  → 因此本任务【不要再】起容器 MySQL。若确需重建数据，执行 `.\scripts\import-db.ps1`（幂等）。
- 本机 MySQL 的 root 密码由人另行提供，【不得】写入仓库任何文件或报告。
- seed.sql 当前只有 6 条 skills，且 phase 值有误（详见下方冻结表）。
- Redis 现由 Docker 提供（容器 `verbot-redis`，6379 + RedisInsight 8001），
  已实测 `docker exec verbot-redis redis-cli ping` → `PONG`、healthcheck 为 `healthy`。
- Redis 键 session:global:{user_id} 的类型为 List（ADR v1.6 已回填，此前 §6 写 Hash 是过期的）。

【可写路径】
- database/seed.sql
- scripts/verify-db.ps1（新建，数据库校验脚本）
- doc/电子规划/p1/gate0-报告/G0-2-报告.md（新建）

【禁止改动】
- 【重要】不得修改 ai-python/app/tools/registry.py。该文件属 AG-PY-TOOL 的所有权范围
  （见 doc/多Agent执行计划.md §1.2 文件所有权矩阵）。本任务只负责把 seed.sql 改成
  与 P1落地设计 §4.8 冻结表一致，并在报告中列出 registry.py 需要的对应改动，
  交由 T1（AG-PY-TOOL）执行。跨所有权写文件是多智能体并行最典型的冲突来源。
- 不得修改 database/schema.sql，除非真实导入报错且报错原因是 schema.sql 自身的语法或
  约束错误。若需修改，必须同时满足：① 只做最小必要修改；② 在报告中逐条说明改了什么、
    为什么、是否需要同步 doc/电子规划/p0/数据库设计.html；③ 不得为了绕过报错而删除字段、
    删除外键、放宽约束或改字段类型。
- 不得修改 scripts/docker-compose.yml 的【服务定义、profile、端口、镜像版本】。
  该文件已按 ADR v1.7 调整完毕（`mysql` 挂 `profiles: ["docker-mysql"]`、`redis` 默认启动），
  仅允许在顶部注释区补充说明文字。
- 不得修改 scripts/import-db.ps1 与 scripts/dev.ps1（本任务只【新增】scripts/verify-db.ps1）。
- 不得修改 .gitignore。
- 不得把任何真实密钥、密码写入 seed.sql 或提交到仓库。
  docker-compose.yml 里的 MYSQL_ROOT_PASSWORD: verbot123 是本地开发用值，保持不变。

【已知陷阱】
1. 【3306 已被本机 MySQL 占用】不要再起容器 MySQL，否则端口冲突。
   判断当前占用者：
   Get-NetTCPConnection -LocalPort 3306 -State Listen -ErrorAction SilentlyContinue |
     Select-Object -First 1 -ExpandProperty OwningProcess |
     ForEach-Object { (Get-Process -Id $_).ProcessName }
   期望输出 `mysqld`。
2. 【本机 MySQL 没有"数据卷"概念】所以原文里的「down -v 重建」在本项目【不适用】。
   需要重建数据时用 `.\scripts\import-db.ps1`（幂等，可重复跑）；
   只有确实要清库时才加 `-Drop`（脚本自带二次确认）。
3. 【连接参数】本机 MySQL 8.0 端口 3306，客户端在
   `C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe`（`import-db.ps1` 会自动探测，
   也可用 `-MysqlExe` 显式指定）。密码通过 `MYSQL_PWD` 环境变量传入，
   **不要写在命令行上**（会触发 mysql 的 insecure 警告，也会暴露在进程命令行里）。
4. seed.sql 开头有 `DELETE FROM skills;`，会级联清除 agent_skills 的绑定关系
   （这是设计如此，seed.sql 注释里写了）。注意 skills 的插入是**普通 `INSERT`**
   （**没有** `ON DUPLICATE KEY UPDATE`），幂等性**完全依赖开头那条 DELETE**，
   因此**不要删掉它**，也不要给它加 WHERE 条件。
5. ADR §15 第 6 条备案：schema.sql 为全部表补齐了 updated_at，但数据库设计.html 中有
   9 张表只定义了 created_at。这是【已备案的规范化差异】，不要试图"对齐"回去。
6. ADR §15 第 7 条备案：schema.sql 相对 html 做了三处规范化（主键改 BIGINT UNSIGNED、
   索引外键统一命名、补入 2 条遗漏外键）。同样是已备案差异，以 schema.sql 为准。

【动作】
第一部分：数据库复验（第 (a) 部分，工作量已大幅缩小）
1. 确认 【本机 MySQL 已就绪】，**不是** Docker：
   - `Get-NetTCPConnection -LocalPort 3306 -State Listen` → 期望占用进程为 `mysqld`
   - 若未监听：先 `net start MySQL80`；仍失败则【停止并上报】。
     **不要**在未经许可的情况下改用容器 MySQL（数据源变更会与 `.env` 不一致）。
2. 确认 Redis 由 Docker 提供且可用：
   - `docker compose -f scripts/docker-compose.yml ps` → 期望**只有** `verbot-redis`，状态 healthy
   - `docker exec verbot-redis redis-cli ping` → 期望 `PONG`
   - **不要**执行 `dev.ps1 reset`（它删的是 Redis 卷，与本任务的数据库无关）
3. 用 `.\scripts\import-db.ps1` 对本机库做一次**幂等重跑**（它会重新执行 schema.sql +
   seed.sql 并打印 7 组校验表），把它**完整输出**记进报告。该脚本会自动探测 `mysql.exe`、
   自动检查 3306、密码可交互输入或用 `-Password` 传入。
4. 逐项校验（命令用**本机 mysql 客户端**执行，不要进容器；命令与输出都记进报告）：
   - SHOW DATABASES; 确认 verbot 库存在
   - USE verbot; SHOW TABLES; 确认返回 17 行，且表名与上方【已核实的事实】列表完全一致
   - 校验字符集：SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
     FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='verbot';
     期望 utf8mb4 / utf8mb4_unicode_ci
   - 校验外键数量与命名：SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
     WHERE TABLE_SCHEMA='verbot' AND CONSTRAINT_TYPE='FOREIGN KEY';  期望 **28**
     再列出 CONSTRAINT_NAME，确认全部以 fk_ 开头
   - 校验索引命名：SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS
     WHERE TABLE_SCHEMA='verbot' AND INDEX_NAME<>'PRIMARY' ORDER BY INDEX_NAME;
     确认全部以 idx_ 或 uk_ 开头
   - 校验无驼峰列名：SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS
     WHERE TABLE_SCHEMA='verbot' AND BINARY COLUMN_NAME REGEXP '[A-Z]';
     期望返回 0 行
   - 确认无旧表名残留：SHOW TABLES LIKE '%agent_states%'; 与 '%action_logs%'; 与
     '%user_memories%'; 三者都应返回 0 行（R7 已废弃这些表名）
   - 备案值（与基线对照）：JSON 列 **8** 个、视图 **0** 个、触发器 **0** 个、users **0** 行
5. 把上述校验固化为 scripts/verify-db.ps1，使其可重复执行并输出通过/失败汇总。
   （`import-db.ps1` 内置了一部分校验，但它是**导入**脚本；
   `verify-db.ps1` 应当是**只读**的独立校验脚本，两者职责分开。）

第二部分：冻结工具清单
6. 按 doc/电子规划/p1/P1落地设计.md §4.8 的冻结表修改 database/seed.sql 的 skills 插入语句，
   目标是 8 条记录，字段为 (skill_code, name, description, parameters, phase, is_active)：

   | skill_code     | phase | is_active | 当前 seed.sql 状态 | 需要的动作 |
   |----------------|-------|-----------|--------------------|------------|
   | file_search    | P1    | 1         | 存在，phase=P0     | 改 phase 为 P1 |
   | file_read      | P1    | 1         | 存在，phase=P0     | 改 phase 为 P1 |
   | file_write     | P1    | 1         | 【缺失】           | 新增 |
   | system_monitor | P1    | 1         | 存在，phase=P1     | 不变 |
   | web_search     | P1    | 1         | 存在，phase=P0     | 改 phase 为 P1 |
   | web_scrape     | P1    | 1         | 存在，phase=P1     | 不变 |
   | code_exec      | P2    | 0         | 存在，phase=P1     | 改 phase 为 P2，is_active 改 0 |
   | shell_exec     | P2    | 0         | 【缺失】           | 新增，phase=P2，is_active=0 |

   新增的两条需要写完整的 name（中文）、description（说明用途与适用场景，
   参照现有 6 条的行文风格与长度）、parameters（JSON 字符串，描述参数名与类型）。
   file_write 的 parameters 建议为 {"path":"string","content":"string","mode":"string"}；
   shell_exec 的 parameters 建议为 {"command":"string","cwd":"string"}。
   code_exec 的 phase 改为 P2 的依据是 ADR D15（P0/P1 禁用 exec 类工具）。
   is_active 置 0 表示前端 Skills 页只读展示时不显示为可用。
7. 更新 seed.sql 的注释：把「共 6 条」改为「共 8 条（6 条 P1 可用 + 2 条 P2 门禁）」，
   并把末尾校验注释里的「应返回 6 行」改为「应返回 8 行」。
8. 重新执行导入（本机 MySQL，**不要**用 down -v），然后确认：
   `.\scripts\import-db.ps1`
   `SELECT skill_code, phase, is_active FROM skills ORDER BY skill_code;`
   返回 **8 行**且与上表完全一致。
9. 在报告中列出 ai-python/app/tools/registry.py 需要做的对应改动（供 T1 执行）：
    需补登记 system_monitor、web_search、web_scrape 三个 ToolSpec；
    file_write 已存在但需确认 phase 为 P1；
    code_exec 与 shell_exec 的 phase 已是 P2，确认不变。
    【只列出，不要动手改】。

第三部分：演示 Agent 种子数据
10. 按 ADR 纠正项 C2，在 seed.sql 增加一个 P1 演示用的 Agent 配置，使其 workspace_path
    指向一个可演示的目录（建议当前用户的 Desktop）。这样 P1 的标志性演示
    「帮我看看桌面上有哪些 PDF 文件」才能通过沙箱白名单——
    注意【不要】通过放宽 sandbox_guard 的白名单来实现，安全边界由数据配置决定。
    先读 schema.sql 确认 agent_configs 表的必填字段与外键约束，
    以及是否需要先有一个 users 记录作为外键父行。若需要，一并插入一个演示用户
    （密码字段用 BCrypt cost=10 的哈希，可参考 auth 模块现有实现；
     【绝不能】写明文密码，也不要写真实可用的弱口令——用一个明显是演示值的哈希）。
    若 agent_configs 有 is_deleted / expire_at 等回收站字段，按默认未删除填写。

【验收标准】
- [ ] 3306 由**本机 `mysqld`** 监听（附 `Get-NetTCPConnection` 的输出），
      **未**启动容器 MySQL（`docker compose ps` 中不出现 verbot-mysql）
- [ ] Redis(6379) 与 RedisInsight(8001) 两端口监听，`redis-cli ping` 返回 PONG
- [ ] schema.sql 与 seed.sql 在**本机 MySQL 8.0** 上执行【无报错】，
      附 `import-db.ps1` 的完整输出作为证据
- [ ] SHOW TABLES 返回【17 行】，表名与清单完全一致
- [ ] 字符集为 utf8mb4 / utf8mb4_unicode_ci
- [ ] 外键共 **28** 条且全部 `fk_` 前缀、索引全部 `idx_`/`uk_` 前缀、
      无驼峰列名（三条校验命令均附输出）
- [ ] JSON 列 8 个、视图 0 个、触发器 0 个（与基线一致）
- [ ] agent_states / action_logs / user_memories 三个旧表名均不存在
- [ ] SELECT skill_code, phase, is_active FROM skills ORDER BY skill_code 返回【8 行】
      且与冻结表逐项一致（对照：当前实际是 6 行且 phase 有误，改动后必须为 8 行）
- [ ] seed.sql 可重复执行（连续跑两次 `import-db.ps1`，第二次无报错且结果一致）
- [ ] scripts/verify-db.ps1 存在且可独立运行，输出通过/失败汇总（**只读**，不改数据）
- [ ] 演示 Agent 已插入，其 workspace_path 是一个真实存在的目录
- [ ] 报告中已列出 registry.py 需要的改动清单（但未实际修改该文件）
- [ ] git status 显示：只有 database/seed.sql、scripts/verify-db.ps1、报告文件被修改/新增；
      schema.sql 若被修改需单独说明原因

【上报条件】
- 本机 MySQL 服务无法启动（`net start MySQL80` 失败），或 3306 被非 mysqld 进程占用
- schema.sql 在本机 MySQL 上报错，且报错原因不是「库已存在」这类幂等性问题
- agent_configs 表的必填字段与 P1落地设计 §4.8 或 schema.sql 的注释描述不符
- 需要修改 schema.sql 的表结构（加字段/改类型/删约束）才能完成演示 Agent 的插入
- seed.sql 中 skills 表的字段与 schema.sql 定义不一致
- 需要把本机 MySQL 的 root 密码写进仓库任何文件或报告——**这属于禁止事项，直接停止**

【执行报告格式】
# G0-2 执行报告
## 一、结论
## 二、数据库复验结果（本机 MySQL 8.0.x；含全部校验命令与实际输出；
##     对照基线：17 表 / 28 外键 / 8 JSON 列 / 6→8 行 skills）
## 三、schema.sql 是否被修改（若修改，逐条说明原因与影响）
## 四、工具清单冻结结果（8 行 skills 的实际查询输出）
## 五、registry.py 待改清单（交 T1 执行）
## 六、演示 Agent 与演示用户的种子数据说明
## 七、遗留问题与需人确认事项
## 八、git diff / git status 原始输出
````

---

## G0-3 · 补齐语音契约、API Key 传递与 P1 链路 TODO

````markdown
【任务编号】G0-3
【智能体角色】AG-ARCH（架构守门）
【驱动者】成员 A（AG-ARCH 是唯一可改 contracts/** 的角色）

【任务目标】
把 P1 编码所依赖的接口契约补齐到「可以照着写代码、不需要再猜」的程度。
P0 的完成定义里「契约冻结」这一条至今未达成，本任务是闭合它的主力。
具体要解决四个缺口：
(a) 语音接口【完全没有契约】——代码里已有 /api/v1/voice/asr 与 /tts，
    但 contracts/openapi/ 两份 yaml 里一个 voice 路径都没有。
(b) 语音接口的【鉴权通道是错的】——挂的是 X-Internal-Key，而它要被浏览器里的
    Vue 页面调用，前端持不了内部密钥。
(c) API Key 的传递方式【三份材料三种说法，且契约里一个都没定义】——
    这是 P1 硬阻塞：拿不到 Key，core/llm.py 就无法调用百炼。
(d) tts_request 事件的 payload 至今是「占位推导」，以及 P1 链路上 5 个接口的
    请求体/响应体缺失。

【权威依据】
1. doc/架构决策记录.md v1.7 —— §8 接口与契约修订项（R1-R15）、D1/D2/D3/D5/D26/D31/D36/D37/D39、
   §15 第 3/5/11/12 条
2. doc/电子规划/p1/P1落地设计.md —— §三 语音链路设计、§7.2 API Key 传递、§九 错误码
3. contracts/ws/events.md —— 第 1-3、6-7 节【已冻结，不得修改】；§5.6 是本任务要回填的
4. ai-python/app/schemas/voice.py —— 语音入参出参模型的【既有实现】，契约要向它对齐，
   而不是反过来（该文件已按整段上传形态设计，与 D31 一致）
5. ai-python/app/schemas/internal.py、app/schemas/callback.py —— 内部与回调模型，
   其中标注了多处「契约未定义，禁止虚构 schema」

【已裁决的决策，直接采用，不要再讨论】
- D31：P1 语音走【HTTP 整段上传】（push-to-talk 松键即传）。流式音频 WS 端点推迟到 P2。
  注意区分：传输形态是整段上传，但模型仍用 -streaming 版本，两者不矛盾。
- 纠正项 C1：语音接口鉴权由 X-Internal-Key 改为【JWT】。依据是 ADR §8 的既有铁律
  「用户侧全部走 JWT，X-Internal-Key 仅用于 /api/v1/callback/**」，
  以及 D14「桌面语音助手是 Vue 内置功能页」——浏览器无法安全持有内部密钥。
- N1 裁决：API Key 由 Java 在 POST /api/v1/agents/{agent_id}/start 的【请求体内】下发，
  字段名 api_key。【不新增 /decrypt 端点】——多一个端点等于多一个密钥泄漏面。
  注意：原《安全沙箱架构设计.docx》§4.1 写的 GET /api/v1/api-keys/{keyId}/decrypt
  这个端点在 java-api.yaml 的 47 个路径中【根本不存在】，属过期文档的错误描述，
  该 docx 已降级 L3 无效力，不要照它写。
- D39：多词路径段用 kebab-case 是【被承认的例外】（send-code、reset-password、
  bind-email、check-phone、read-all、unread-count 等 8 处保留不改）；
  但裸 {id} 形式的路径参数要统一为带资源名形式（如 {notification_id}）。
- D26：音频格式为 pcm_16bit_16khz_mono，16kHz 单声道 16bit。
  注意 D26 的「200ms/块 = 6400 字节」是针对【MQTT/ESP32（P5）】的分块规定，
  不要把它当作语音 HTTP 接口的分块要求写进契约。

【可写路径】
- contracts/openapi/python-voice.yaml（新建）
- contracts/openapi/python-internal.yaml
- contracts/openapi/java-api.yaml
- contracts/ws/events.md（【仅】§5.6 tts_request 一节，其余章节禁止改动）
- doc/电子规划/p1/gate0-报告/G0-3-报告.md（新建）

【禁止改动】
- contracts/ws/events.md 的第 1、2、3、6、7 节（端点归属、连接鉴权、消息通用格式、
  断线重连、MQTT 分工）——这些已冻结。第 4 节事件总表与 §5.1-§5.5 只允许在
  确有错误时最小修正，且必须在报告中说明理由。
- contracts/mqtt/topics.md（P5 才启用，D7，本任务不涉及）
- 任何代码文件（本任务只改契约。代码与契约的对齐由 T2/T4 等后续任务负责）
- 任何 doc/电子规划/_L3归档_md/ 下的文件（L3 只读）
- 不得为了「清零 TODO」而虚构字段。源文档确实没有的，保留 # TODO 待确认
  并列出候选方案上报。ai-python/app/schemas/callback.py 第 93 行已确立这条纪律：
  「java-api.yaml 已显式标注以下两个回调的请求体字段未定义，禁止虚构 schema」。

【已知陷阱】
1. java-api.yaml 现有 40 处 # TODO 待确认，python-internal.yaml 现有 8 处。
   【不要试图一次清零全部 48 处】。本任务只要求清零 P1 链路上的 5 个接口，
   其余的保留 TODO 但补一行注释标明「计划在 P2 / P3 清除」。
   为清零而虚构字段比留着 TODO 危害大得多。
2. python-internal.yaml 的 5 个路径是：/api/v1/tasks/execute、
   /api/v1/tasks/{task_id}/stop、/api/v1/agents/{agent_id}/start、
   /api/v1/agents/{agent_id}/stop、/api/v1/tasks/{task_id}/input。
   文件第 49 行注明「文档未定义 Python 内部接口的响应体结构，本文件统一沿用项目
   统一响应体约定」——即 {code, message, data}。补响应体时沿用这个约定。
3. ai-python/app/schemas/internal.py 第 47 行标注「契约未逐字展开 agent_config 对象的
   字段清单」，第 82 行标注「契约未定义 user_id 是否随 12.1 传入；Python 侧做记忆隔离
   需要 user_id」。补 AgentStartRequest 时要把这两个字段一并定清楚：
   user_id 必传（Python 侧记忆隔离与 Redis 键都需要它，且 ADR §5 铁律 3 说
   「Python 信任 Java 传入的 user_id」，说明它确实是传入的）；
   agent_config 的字段清单以 database/schema.sql 的 agent_configs 表为准逐字段展开。
4. 三份 yaml 都要能被 OpenAPI 解析器正常解析。改完必须实际跑一次 lint，
   不要只靠肉眼看缩进。YAML 的缩进错误非常隐蔽。
5. 所有新增字段名一律 snake_case（D5）。描述文字用中文，与现有文件风格一致。
6. events.md §5.6 现有内容明确标注了「上表字段与 JSON 示例为按同族事件与 MQTT
   verbot/tts/audio 载荷风格推导的【最小占位】，【非源文档原文】，实现前必须与
   Python／前端确认后回填本文件」。回填时要【删除】这段存疑说明，
   换成正式定义 + 决策依据（写明依据 D31 与 ai-python/app/services/tts.py 的实际返回）。

【动作】
第一部分：新建语音契约
1. 先读 ai-python/app/schemas/voice.py 全文，把 VoiceAsrRequest / VoiceAsrResponse /
   VoiceTtsRequest / VoiceTtsResponse 四个模型的字段、类型、默认值、描述逐一抄录清楚。
   契约必须与这个既有实现【逐字段一致】，不要另立一套。
   已知字段（仍需你自己核对一遍）：
   - VoiceAsrRequest: audio_base64(str, 必填)、audio_format(枚举 pcm/mp3/wav/opus, 默认 pcm)、
     sample_rate(int, 默认 16000)、language(str?, 可空)、session_id(str?, 可空)
   - VoiceAsrResponse: text(str)、session_id(str?)、provider(str, 默认 bailian_streaming)、
     is_fallback(bool, 默认 false)
   - VoiceTtsRequest: text(str, 必填)、session_id(str?)、instruction(str?, 控制语速与情绪)
   - VoiceTtsResponse: audio_base64(str)、audio_format(默认 mp3)、sample_rate(默认 24000)、
     session_id(str?)
2. 新建 contracts/openapi/python-voice.yaml，参照 python-internal.yaml 的文件结构
   （openapi 版本、info、servers、securitySchemes、paths、components/schemas 的组织方式）
   保持一致风格。内容包含：
   - info：title、version、description（说明本文件是语音接口的唯一真源，
     依据 ADR D18/D19/D31/D37 与 P1落地设计 §三）
   - servers：http://localhost:8000
   - securitySchemes：定义 JWT 的 Bearer 认证（bearerAuth），并在两个接口上启用。
     【不要】定义 X-Internal-Key——语音接口是用户侧接口（纠正项 C1）。
   - paths：POST /api/v1/voice/asr 与 POST /api/v1/voice/tts，
     各自的 requestBody、200 响应、以及错误响应
     （401 未认证、413 音频超上限、501 能力未实现、502 上游百炼调用失败）
   - components/schemas：上述四个模型，字段名与类型严格对齐 voice.py
   - 在描述中写明：P1 为整段上传形态（D31）；音频格式 pcm_16bit_16khz_mono（D26）；
     建议单次上传上限 5MB / 60 秒，超限返回 413；
     ASR/TTS 底层走 DashScope 原生 WebSocket，不能复用 OpenAI 兼容客户端（ADR §13）；
     TTS 的 model 与 voice 必须同系列，跨系列返回 InvalidParameter（D19）
3. 在 python-voice.yaml 或 java-api.yaml 的合适位置补一句交叉引用说明：
   桌面语音助手页（frontend/src/views/Voice.vue）直接调用 Python 8000 的这两个接口，
   不经 Java 代理（依据 D3「WebSocket 端点只保留 Python 8000 一个」的同源思路，
   以及 D14「语音助手是前端内置功能页」）。

第二部分：补 API Key 传递契约
4. 在 contracts/openapi/python-internal.yaml 中，找到 /api/v1/agents/{agent_id}/start
   对应的请求体 schema（若尚无强类型 schema 则新建 AgentStartRequest），补入：
   - user_id: integer(int64)，必填。说明：Python 侧用于记忆隔离与 Redis 键构造，
     依据 ADR §5 铁律 3「Python 信任 Java 传入的 user_id，不再校验 Token」
   - agent_config: object，必填。按 database/schema.sql 的 agent_configs 表逐字段展开
     （先读该表定义，把每个列名转为 snake_case 的 JSON 字段，标注类型与是否可空）。
     注意 Python 对 agent_configs 是【只读】（ADR §5 铁律 1）
   - api_key: string，必填。description 中必须写明：
     「解密后的模型密钥。Python 侧用 pydantic SecretStr 承载，序列化与日志中自动遮蔽。
      仅在本请求体内传递，不落盘、不回显、不写入任何日志。
      依据 ADR §5 API Key 密文的数据归属（Java 写入，Java + Python 内存解密）
      与 doc/安全沙箱设计.md §5」
   - 删除该接口原有的 # TODO 待确认 注释，替换为决策依据说明
5. 同步修正 ai-python/app/schemas/internal.py 里对应的 TODO 注释？
   【不要】。该文件属 AG-PY-CORE 的所有权范围。只在报告中列出需要它做的改动：
   第 67 行的 TODO(P1) 可移除并补 api_key: SecretStr 字段；
   第 47 行与第 82 行的 TODO 可移除（契约已定）。

第三部分：回填 tts_request 与清零 P1 链路 TODO
6. 修改 contracts/ws/events.md 的 §5.6：
   - 先读 ai-python/app/services/tts.py 与 app/schemas/voice.py，
     确认 TTS 的实际返回形态（audio_base64 / audio_format / sample_rate / session_id）
   - 按 D31，P1 的 TTS 是【前端主动 POST /api/v1/voice/tts 拿音频】，
     那么 tts_request 这个 WS 事件的语义需要明确：它用于【Agent 主动要求前端播报】的场景
     （如状态变为 waiting_input/error/done 时的语音提示，见 P1落地设计 §6.1），
     而不是替代 HTTP 合成接口。把这个语义写清楚。
   - 给出正式字段表与 JSON 示例。建议字段：agent_id(Long)、agent_name(String)、
     text(String, 待播报文本)、session_id(String)、priority(String, 可选)、
     trigger(String, 触发来源，如 status_change / task_done)。
     【但必须以你读到的实际代码与 events.md 同族事件的风格为准】，
     若与上述建议冲突，以代码和同族事件为准并在报告中说明。
   - 【删除】该节末尾的「存疑说明（待契约冻结前确认）」整段，
     替换为「本节字段已于 2026-10-01 按 ADR D31 与 services/tts.py 实际实现正式定义」
   - 同步更新第 4 节事件总表里 tts_request 那一行的「关键字段」列
     （原为「见 4.6（源文档未给出字段明细）」）
7. 清零下列 5 个 P1 链路接口的 # TODO 待确认：
   python-internal.yaml：
   - POST /api/v1/tasks/execute（补响应体，沿用 {code,message,data}）
   - POST /api/v1/tasks/{task_id}/stop（补请求体与响应体）
   - POST /api/v1/agents/{agent_id}/start（第 4 步已做）
   java-api.yaml：
   - PUT /api/v1/callback/tasks/{task_id}/status（补请求体。
     参照 ai-python/app/schemas/callback.py 里已有的模型定义，逐字段对齐）
   - POST /api/v1/callback/tasks/{task_id}/steps（同上，
     步骤字段应与 events.md §5.2 task_progress 的 data 字段一一对应：
     step_order / total_steps / progress / step_description / tool_used）
   补的时候先读 ai-python/app/schemas/callback.py 与 app/schemas/internal.py，
   那里已经有一部分强类型定义，契约要与它们一致，不要另立一套。
8. 其余 43 处 TODO：不删、不虚构，只在每处补一行注释
   # 计划清除阶段：P2（或 P3），理由：xxx
9. 统一裸 {id} 路径参数为带资源名形式（D39）。先在 java-api.yaml 中检索所有 {id}，
   列出清单，逐个改为 {notification_id}、{output_id}、{memory_id}、{key_id} 等。
   【注意】改路径参数名会同时影响 Java Controller 的 @PathVariable 与前端 api/*.ts，
   所以本步骤只改【契约】，并在报告中列出受影响的代码位置清单，交由 T4/T8 同步。
   若你判断这项改动风险过大（影响面广、易漏改），可以只做清单不改契约，
   但必须在报告中明确说明并给出建议——这属于允许的上报，不算未完成。
10. 把 prototype/ui-prototype.html 与 P0待办清单.html 里出现的非正式路径
    （/api/v1/password/reset、/api/v1/conversations、/api/v1/user/*）
    对齐到 java-api.yaml 的正式路径（/api/v1/auth/reset-password、
    /api/v1/agents/{agent_id}/conversations、/api/v1/users/*）。
    这两个文件属 L3，【不要修改文件本身】，只在报告中列出对照表，
    并确认 doc/文档索引与效力等级.md §5.3 已记录该差异（已记录，核对即可）。

第四部分：校验
11. 对三份 yaml 逐个执行 OpenAPI 校验。可用 npx @redocly/cli lint <file>，
    或 python 的 openapi-spec-validator，或任何等效工具。
    【必须实际运行】，把输出附进报告。若有 error 必须修到 0 error；
    warning 可以保留但要逐条说明是否可接受。
12. 撰写执行报告。

【验收标准】
- [ ] contracts/openapi/python-voice.yaml 已创建，含 2 个路径、4 个 schema、
      bearerAuth 安全方案，且【不含】任何 X-Internal-Key 定义
- [ ] python-voice.yaml 的字段与 ai-python/app/schemas/voice.py 【逐字段一致】
      （报告中给出并排对照表）
- [ ] python-internal.yaml 的 AgentStartRequest 含 user_id、agent_config、api_key 三个字段，
      api_key 的 description 含 SecretStr 与「不落盘不回显不写日志」的约束
- [ ] agent_config 的字段清单与 database/schema.sql 的 agent_configs 表逐字段对应
- [ ] events.md §5.6 的「存疑说明」已删除，tts_request 有正式字段表与 JSON 示例，
      第 4 节事件总表对应行已更新
- [ ] events.md 第 1、2、3、6、7 节【无任何改动】（附 git diff 证明）
- [ ] P1 链路 5 个接口的 # TODO 待确认 已清零
- [ ] 其余 TODO 均补有「计划清除阶段」注释，且【没有新增任何虚构字段】
- [ ] 三份 yaml 的 OpenAPI lint 结果为 0 error，附实际输出
- [ ] 报告含：{id} 路径参数改名清单及受影响代码位置、
      internal.py 与 callback.py 需要的对应改动清单、L3 文档路径差异对照表

【上报条件】
- ai-python/app/schemas/voice.py 的实际字段与本提示词第 1 步列出的不一致
- database/schema.sql 的 agent_configs 表缺少 Python 初始化 Agent 所必需的字段
- events.md 的 tts_request 语义无法从现有代码推断（即 services/tts.py 与
  routers/ws.py 都没有相关线索），需要人来定义这个事件到底做什么用
- 发现 java-api.yaml 与 python-internal.yaml 对同一接口的定义互相矛盾
- OpenAPI lint 报出无法通过修改本任务范围内的文件解决的 error
- 需要修改 events.md 第 1-3、6-7 节才能保持一致性

【执行报告格式】
# G0-3 执行报告
## 一、结论
## 二、python-voice.yaml 与 voice.py 的字段对照表
## 三、API Key 传递契约的最终定义（含 agent_config 字段展开）
## 四、tts_request 的正式定义与推断依据
## 五、P1 链路 5 个接口的 TODO 清零明细
## 六、剩余 TODO 的阶段归属统计（P2 几处 / P3 几处）
## 七、OpenAPI lint 实际输出
## 八、需下游任务同步的改动清单（{id} 改名、internal.py、callback.py）
## 九、git diff / git status 原始输出
````

---

## G0-4 · 清理失效文档引用与漂移

````markdown
【任务编号】G0-4
【智能体角色】AG-ARCH（架构守门）
【驱动者】成员 A

【任务目标】
消除「代码引用了一份不存在的规范文档」这个问题，并核对分层治理的落地情况。
背景：ai-python 有 7 个文件、backend-java 有 1 个文件在注释里精确引用
scaffold_spec.md 的小节号（§8/§9/§10.3/§10.6/§10.7/§11），
但全仓库检索【不存在这个文件】。智能体被要求「遵循 §10.6」时无从查证，只能猜测，
这是多智能体并行生产代码时最典型的分歧来源。

本任务在 v1.0 计划里还包含「逐条修订 6 份过期 docx」，但 D29 已裁决改为
【分层治理 + L3 只读不维护】，且相关工作已完成（见下方【已完成，只需核对】），
所以本任务的实际工作量集中在代码注释清理。

【权威依据】
1. doc/文档索引与效力等级.md —— §七「代码内文档引用的清理规则」给出了【逐文件对照表】，
   这是本任务的直接执行依据，务必先完整读一遍
2. doc/架构决策记录.md v1.7 —— D15/D18/D19/D27/D28/D31/D32/D36/D37/D40（注释要改指向这些决策号）、
   §9 阶段规划、§11 沙箱策略、§14 修订历史
3. doc/安全沙箱设计.md v2.0 —— §2 两层隔离、§3 L1 六维度、§3.4 工具门禁
4. doc/电子规划/p1/P1落地设计.md —— §三 语音链路、§四 工具规格
5. doc/多Agent执行计划.md v2.1 —— §1.3 禁止改动区、§1.4 通用交付规范

【已完成，只需核对，不要重做】
以下工作在 2026-10-01 已完成，本任务只需【逐条核对确实到位】，发现缺漏才补：
- doc/文档索引与效力等级.md 已建立（L1/L2/L3 三级效力裁决表）
- doc/安全沙箱设计.md v2.0 已建立，替代《安全沙箱架构设计.docx》，Pyodide 已彻底移除
- doc/电子规划/p1/P1落地设计.md 已建立，填补了原本为空的 p1/ 目录
- 14 份 docx 的 markdown 副本已落盘 doc/电子规划/_L3归档_md/，每份顶部带过期水印
- doc/架构决策记录.md 已升级到 v1.7：新增 D29-D40、§6 的 session:global 类型已由 Hash
  回填为 List（消除与 §15 第 2 条的矛盾）、§9 已重排并新增 §9.2/§9.3、
  §10 已新增智能体角色映射表、§11 已重写为两层隔离、§15 已新增第 9-18 条
- doc/多Agent执行计划.md 已升级到 v2.1

【可写路径】
- ai-python/app/safety/sandbox_guard.py（仅注释与 docstring）
- ai-python/app/tools/registry.py（仅注释与 docstring）
- ai-python/app/routers/voice.py（仅注释与 docstring）
- ai-python/app/core/orchestrator.py（仅注释与 docstring）
- ai-python/app/schemas/common.py（仅注释与 docstring）
- ai-python/app/schemas/voice.py（仅注释与 docstring）
- ai-python/tests/test_health.py（仅注释与 docstring）
- backend-java/src/main/java/com/verbot/common/web/HealthController.java（【仅】Javadoc 注释）
- doc/电子规划/p1/gate0-报告/G0-4-报告.md（新建）

【禁止改动 —— 本任务的约束比一般项目更严】
- 【只允许改注释文字】。上述 8 个文件中，不得改动任何一行可执行代码：
  不得改函数签名、不得改 import、不得改类名/变量名、不得改常量值、
  不得改装饰器、不得改逻辑分支、不得增删空行以外的任何代码结构。
- 其中 sandbox_guard.py、schemas/common.py、schemas/voice.py、HealthController.java
  属 doc/多Agent执行计划.md §1.3 的【禁止改动区】。本任务获得的是
  「仅清理注释」的受限授权，超出这个范围即属违规。
- test_health.py 里的断言与测试逻辑一律不动。改完必须跑 pytest 确认 39 个用例全通过。
- 不得修改 doc/电子规划/_L3归档_md/ 下任何文件（L3 只读）。
- 不得修改 doc/架构决策记录.md（若要新增决策号，那是另一个任务，需单独走流程）。
- 不得修改 contracts/**（那是 G0-3 的范围，两个任务若同时跑会冲突）。
- 【不要】试图去修改那 14 份 docx 原件。D29 已裁决 L3 只读不维护。

【已知陷阱】
1. G0-1 也会修改 HealthController.java 的那一行 Javadoc（它的【已知陷阱】第 5 条）。
   【两个任务不能同时跑】，否则会产生冲突。若 G0-1 已经改过，本任务跳过该文件并核对即可。
2. 这些文件的 docstring 是「本文件用途 / 依据契约 / 主要责任模块 / 阶段说明」的
   四段式结构，写得相当规整。替换引用时要【保持这个结构与行文风格】，
   不要把整段 docstring 删掉换成一行了事——那些 docstring 本身有价值，
   只是引用的文档名错了。
3. 引用不能只写「见 ADR」，要写到【具体决策号或小节号】，
   否则等于把一个无效引用换成另一个模糊引用。
4. doc/ 下的文档里出现 scaffold_spec 字样是【允许且必要的】
   （doc/文档索引与效力等级.md §七 就是在讲怎么清理它）。
   验收时的 grep 范围应限定在代码文件（*.py 与 *.java），不要全仓库无差别 grep。
5. 《需求文档》的优先级 P0/P1/P2 与阶段号 P0-P4 一词两义的问题（ADR §15 第 15 条 / D33），
   由于该 docx 已降级 L3 只读，【不通过改 docx 解决】，而是通过在 L1 文档中
   声明正确读法来解决。核对 doc/文档索引与效力等级.md §5.2 的需求文档条目
   是否已写明这一点；若没写清楚，可以在该 md 的对应表格单元格里补一句说明
   （该文件属 AG-ARCH 可写范围）。

【动作】
1. 先完整读 doc/文档索引与效力等级.md §七 的对照表，它列出了 8 个文件各自引用了
   哪些小节、应改为什么。以该表为准执行。
2. 全仓库检索代码文件里的 scaffold_spec 引用，确认清单完整（应命中 8 个文件）：
   在 ai-python 与 backend-java 目录下检索关键字 scaffold_spec。
   若命中了对照表之外的文件，【停止并上报】——说明还有未登记的引用。
3. 逐个文件替换引用。对照表摘要（仍以 §七 原文为准）：
   - app/safety/sandbox_guard.py：§10「安全基线」/§10.3/§10.6/§10.7
     → doc/安全沙箱设计.md §2、§3、§3.4；ADR D15、D32
   - app/tools/registry.py：§10.6/§11 → ADR D15、D36；doc/安全沙箱设计.md §3.4
   - app/routers/voice.py：§8/§9/§11 → ADR D18、D19、D31、D37；
     contracts/openapi/python-voice.yaml（G0-3 产出）；doc/电子规划/p1/P1落地设计.md §三
   - app/core/orchestrator.py：§11 → ADR §9；doc/多Agent执行计划.md §1.4
   - app/schemas/common.py：§11 → doc/多Agent执行计划.md §1.4 第 1 条（不留假实现）
   - app/schemas/voice.py：§8/§9 → ADR D18、D19、D31；doc/电子规划/p1/P1落地设计.md §三
   - tests/test_health.py：§10.6 → ADR D15
   - backend-java/.../common/web/HealthController.java：§11
     → ADR §3 服务拓扑；README.md 验证清单
4. 注意 app/routers/voice.py 的 docstring 里还有一段
   「TODO(P1)：语音接口的 URL 路径与鉴权通道在 contracts/openapi/ 中尚未定义，
   当前暂挂在 Python 内部通道（X-Internal-Key），联调前必须与 Java/前端确认。」
   这段话在 G0-3 与纠正项 C1 之后已经【过期】——契约即将由 G0-3 定义、
   鉴权已裁决改为 JWT。把这段 TODO 更新为反映当前决策的表述
   （引用 D31 与纠正项 C1），但【不要】在本任务里改代码里的
   dependencies=[Depends(require_internal_key)]——那是 T2 的工作，
   本任务只改注释。若 G0-3 尚未完成、python-voice.yaml 还不存在，
   则把引用写成「契约见 contracts/openapi/python-voice.yaml（G0-3 产出）」即可。
5. 同理，app/core/orchestrator.py 与 app/schemas/internal.py 里关于
   「契约未定义 API Key 传递字段」的注释，在 N1 裁决后也已过期。
   orchestrator.py 在本任务可写范围内，可更新其注释；
   schemas/internal.py 【不在】本任务可写范围内（属 AG-PY-CORE），
   只在报告中列出建议改动。
6. 核对【已完成，只需核对】清单里的 6 项是否确实到位，逐项在报告中给出证据
   （文件是否存在、行数、关键内容摘录）。
7. 运行 ai-python 的测试：pytest。必须保持 39 个用例全通过。
   若有用例失败，说明你改到了代码而不只是注释，立即回滚该文件并重做。
8. 运行前端的类型检查与构建（若环境允许）：确认注释改动没有意外影响。
   Python 注释改动理论上不影响前端，此步可跳过并说明。
9. 撰写执行报告。

【验收标准】
- [ ] 在 ai-python/**/*.py 与 backend-java/**/*.java 范围内检索 scaffold_spec，
      返回【0 个匹配】，附检索命令与输出
- [ ] 8 个文件的改动【全部只在注释/docstring/Javadoc 内】。
      用 git diff 逐个文件确认，报告中附每个文件的 diff，
      并明确标注「本文件无代码逻辑变化」
- [ ] 每处新引用都指向【具体的】决策号或文档小节号，不存在「见 ADR」这类模糊引用
- [ ] 四段式 docstring 结构（本文件用途/依据契约/主要责任模块/阶段说明）保持完整
- [ ] pytest 结果为 39 passed，附完整输出末尾
- [ ] voice.py 中关于「契约尚未定义」「暂挂 X-Internal-Key」的过期 TODO 已更新为
      反映 D31 与纠正项 C1 的表述
- [ ] 【已完成，只需核对】的 6 项逐条给出核对证据
- [ ] doc/电子规划/_L3归档_md/ 下 14 份文件均未被修改（附 git status 证明）
- [ ] contracts/** 下任何文件均未被本任务修改（避免与 G0-3 冲突，附 git status 证明）
- [ ] 报告含 schemas/internal.py 的建议改动清单（未实际修改）

【上报条件】
- 检索到对照表之外的第 9 个（或更多）引用 scaffold_spec 的代码文件
- pytest 出现任何失败（说明改动越界了）
- 某个文件的注释与代码逻辑本身矛盾，改注释无法解决（例如注释说禁用了某工具，
  但代码实际放行）——这类属于代码缺陷，不是注释问题
- 需要修改 contracts/** 或 doc/架构决策记录.md 才能保持一致
- G0-1 与本任务对 HealthController.java 产生冲突（说明两个任务被同时派发了）

【执行报告格式】
# G0-4 执行报告
## 一、结论
## 二、scaffold_spec 引用清理明细（文件 → 原引用 → 新引用 → diff）
## 三、代码零改动的证明（逐文件 git diff + 说明）
## 四、pytest 结果
## 五、分层治理落地情况核对（6 项逐条证据）
## 六、过期 TODO 注释的更新明细
## 七、需下游任务同步的改动清单（schemas/internal.py 等）
## 八、git status 原始输出
````

---

## G0-5 · 验证百炼模型可用性（最高风险项，必须最先启动）

````markdown
【任务编号】G0-5
【智能体角色】AG-INFRA（环境与数据）+ 人（提供 DASHSCOPE_API_KEY 与 WorkspaceId）
【驱动者】成员 A

【为什么这是最高优先级】
ADR §13 把「百炼模型名 / 音色可用性」列为【第一条风险】；
P0待办清单 T30 是全清单唯一标注「高风险」的任务，且第 92 行明确写着
「建议在第 1 周就做掉，不要等到第 2 周。它是全项目唯一可能推翻语音／LLM 选型的点，
越早暴露代价越小」。这项从 2026-09-22 立项至今【从未执行过】。

【⚠️⚠️ 已查证的选型陷阱：不要选 filetrans / message 系列 ⚠️⚠️】
百炼「非实时语音识别」分类下有两个型号极易被误选，【都不能用于本项目】：

| 型号 | 为什么不能用 |
|---|---|
| `qwen-audio-3.1-asr-flash-filetrans`（又称 千问3-ASR-Flash-Filetrans） | ① **异步任务模型**：提交任务拿 `task_id` → 每 2 秒轮询 → 拿 `transcription_url`（24 小时有效）→ 再下载 JSON。push-to-talk 场景延迟不可接受。② 官方文档明确：「**仅接受公网音频文件 URL（不支持本地文件上传）**」——用它就得先把浏览器录音传到公网 OSS，架构完全错配。③ 定位是「最长 12 小时录音」「会议转写、通话分析、字幕生成」，还带说话人分离，全是本项目不需要的能力 |
| `qwen-audio-3.1-asr-flash-message` | 同属「非实时语音识别」分类。虽然基于 LLM、热词能力强（"两种自定义热词权重机制"，确实对得上 config.py 的 `asr_hot_words`），但大概率同样是异步任务模型。**若 G0-5 实测发现它是同步的且接受本地音频，可作为备选并上报** |

官方《非实时语音识别》页面（2026-05-18 更新）在概述里做了明确的场景分流：
> 「实时场景（直播字幕、在线会议、**语音助手**等）可使用实时语音识别-千问。」
> —— https://help.aliyun.com/zh/model-studio/qwen-speech-recognition

本项目正是语音助手，因此**必须用「实时语音识别」分类**，即 `qwen3-asr-flash-realtime`
（走 `OmniRealtimeConversation` WebSocket）。

【这与 D31 的"P1 整段上传"不冲突】实时模型的**手动模式**
（`enable_turn_detection=False` + 送完音频调 `commit()`）就是"客户端攒完整段再提交"的用法。
传输形态是整段上传，通道用实时模型——两者是不同维度的事。

【结论】ADR D18 记录的**方向是对的**（用 streaming/realtime 系列），
但具体型号名 `qwen-audio-3.1-asr-flash-streaming` 很可能不存在。
另外官方页面的 tab 里还有一个不带 filetrans 后缀的「千问3-ASR-Flash」，
可能是同步版本，**也要一并试**。

【⚠️ 2026-10-01 新裁决 D40：本项目是【双通道】语音，不是「云 + 一个兜底」⚠️】
ADR v1.7 新增决策 **D40**，改变了本地语音的定位：
- **云端通道** = 本任务验证的百炼实时型号（D18），是**通道**；
- **本地通道** = **SenseVoice-Small**，以**独立 HTTP 服务**形态部署（D40，由 **G0-7** 负责），
  也是**通道**——两条通道地位对等；
- **谁是 P1 主通道，由 G0-5（云端指标）+ G0-7（本地指标）两份报告一起拍板**；
  拍板前 `config.asr_provider` 默认值维持 `cloud`，P1 主链路不变。
- 因此：**本任务不再验证 faster-whisper**（D20 的该部分已作废），
  也**不要**在本任务里装 `funasr` / `torch` / `faster-whisper`。
  本地通道的一切工作归 G0-7。第 21 步已按此改写。
- 本任务要额外做的一件事：把云端侧的**量化指标**（首字延迟 / 准确率 / 是否额外计费 / 离线可用性）
  填进第 30 步的【双通道裁决表】，供下游拍板。

【⚠️⚠️ 本任务已经查出一个可能推翻选型的疑点，请务必优先核实 ⚠️⚠️】
查阅阿里云百炼官方文档（2026-09-28 更新）发现，官方 Python SDK 示例中使用的模型名与
接入地址，与 ADR D18/D19 记录的【不一致】：

| 项 | ADR v1.7 记录 | 官方文档当前示例 | 说明 |
|---|---|---|---|
| ASR 模型名 | qwen-audio-3.1-asr-flash-streaming | **qwen3-asr-flash-realtime** | 命名规律不同（-streaming vs -realtime） |
| ASR 接入地址 | wss://dashscope.aliyuncs.com/api-ws/v1/inference | **wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime** | 路径末段 inference vs realtime；且官方推荐迁移到业务空间专属域名 |
| TTS 模型名 | qwen-audio-3.1-tts-flash | **qwen-audio-3.0-tts-flash**（国际站示例） | 版本号 3.1 vs 3.0 |
| TTS 音色 | longanwen_v3.1 | **longanhuan_v3.6**（国际站示例） | 音色名与版本都不同 |
| SDK 最低版本 | 未记录 | **dashscope >= 1.25.6** | ADR 与 environment.yml 均未锁定此下界 |

【重要】这【不一定】意味着 ADR 是错的：模型可用性随地域（华北2北京 / 新加坡）、
账号开通情况、业务空间配置而异，官方文档示例用的可能只是其中一个可用型号，
旧域名官方也说明「仍可正常使用」。但这也【正是】T30 要验证的东西——
如果 ADR 记的型号在你的账号下不可用，那么 T2（ASR/TTS 实现）、T3（意图识别）、
T6（编排）的全部实现细节都要跟着改，越晚发现代价越大。
所以本任务的第一要务是【用真实密钥逐个试出来到底哪个能用】，而不是照抄任何文档。

【任务目标】
1. 用真实 DASHSCOPE_API_KEY 逐个验证 LLM、ASR、TTS 三条链路的实际可用模型名与音色。
2. 额外验证 web_search 依赖的 enable_search / forced_search 参数是否可用
   （D37 的 web_search 完全建立在此之上；若不可用，D36「P1 做 6 个工具」需重新裁决）。
3. 确认 ASR 的【手动提交模式】可用（P1 是 push-to-talk 整段上传，D31，
   对应官方参数 enable_turn_detection=False + 手动调 commit()）。
4. 把实测结论回填到 ADR（新增或修订 D10/D18/D19），并记录首字延迟等实测指标。
5. 【为 D40 的双通道裁决提供云端侧量化指标】本任务测出的 ASR **首字延迟、准确率、
   是否额外计费、能否离线**，将与 **G0-7** 测出的本地通道指标一起决定谁是 P1 主通道。
   因此这四项**必须给出数字或明确结论**，不能只写"可用"。
   （你只负责**填表与给建议**，【不要】自己改 `config.py` 的 `asr_provider`。）

【权威依据】
1. doc/架构决策记录.md v1.7 —— D10（云端 LLM）、D18（云端 ASR）、D19（云端 TTS）、
   D20（本地兜底默认关闭；**其 faster-whisper 部分已由 D40 取代**）、D37（web_search 用 enable_search）、§13 已知风险第 1/2/3 条
2. doc/电子规划/p1/P1落地设计.md —— §3.3 ASR 实现、§3.4 TTS 实现、§4.5 web_search
3. ai-python/app/core/config.py —— 【受保护文件，只读】。
   注意它已实现「把 BASE_URL 里的 {WorkspaceId} 占位符替换为真实业务空间 ID」的逻辑
   （约第 131 行），说明配置层已经预留了业务空间专属域名的支持，
   这与官方文档推荐的新域名格式一致。先读懂它再决定探针脚本怎么取配置。
4. ai-python/.env.example —— 看需要哪些环境变量
5. 阿里云百炼官方文档（需在任务中实际查阅，不要凭记忆）：
   - 实时语音识别 Python SDK：
     https://help.aliyun.com/zh/model-studio/qwen-asr-realtime-python-sdk
   - 实时语音合成 Python SDK：
     https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-python-sdk
   - 大模型如何联网搜索（enable_search / forced_search）：
     https://help.aliyun.com/zh/model-studio/web-search
   - 通义千问 API 参考：
     https://help.aliyun.com/document_detail/2788811.html
   - 地域与业务空间域名迁移：
     https://help.aliyun.com/zh/model-studio/regions

【已从官方文档核实的 API 形态，可直接采用】
ASR（DashScope Python SDK，dashscope >= 1.25.6）：
- 导入：from dashscope.audio.qwen_omni import OmniRealtimeConversation,
        OmniRealtimeCallback, MultiModality
        from dashscope.audio.qwen_omni.omni_realtime import TranscriptionParams
- 构造：OmniRealtimeConversation(model=..., url=..., callback=...)
        注意官方示例先传 callback=None 构造 conversation，
        再把 conversation 注入 callback（callback.conversation = conversation）
- 连接与会话配置：conversation.connect() 然后 conversation.update_session(
        output_modalities=[MultiModality.TEXT],
        enable_input_audio_transcription=True,
        transcription_params=TranscriptionParams(
            language='zh', sample_rate=16000, input_audio_format="pcm"),
        # P1 push-to-talk 用手动模式：
        enable_turn_detection=False)
- 送音频：conversation.append_audio(base64_str)
  官方示例的 chunk_size=3200 字节（= 100ms @16kHz/16bit/mono），每帧建议 1KB-16KB
- 手动模式下必须调 conversation.commit() 触发识别（关闭 VAD 后服务端不会自动提交）
- 结束：conversation.end_session()（异步版 end_session_async），最后 conversation.close()
- 回调事件类型（在 on_event(response) 里按 response['type'] 分派）：
  'session.created'、'session.updated'、'input_audio_buffer.committed'、
  'input_audio_buffer.speech_started'、'input_audio_buffer.speech_stopped'、
  'conversation.item.input_audio_transcription.text'（中间结果，取 response['text'] 与
  response['stash']）、'conversation.item.input_audio_transcription.completed'
  （最终结果，取 response['transcript']）、'session.finished'
- 音频准备：官方示例读 .pcm 文件（PCM16/16kHz/单声道）。
  若手上只有 mp3/wav，用 ffmpeg 转换：
  ffmpeg -i in.mp3 -ar 16000 -ac 1 -f s16le out.pcm

TTS（DashScope Python SDK）：
- 类：SpeechSynthesizer(model=..., voice=...)
- 调用：audio = synthesizer.call("待合成文本")  # 返回二进制音频
- 首次调用需建立 WebSocket 连接，首包延迟包含连接建立耗时（官方文档明确说明）
- 音色分系统音色与专属音色（声音复刻）；系统音色仅限特定模型系列，
  【model 与 voice 必须同系列】，跨系列直接返回 InvalidParameter（ADR D19 已记录此坑）

⚠️ 注意区分：D26 的「200ms/块 = 6400 字节」是针对 MQTT/ESP32（P5）的分块规定，
   与 ASR 上行的帧大小是两件事。ASR 上行按官方建议（约 100ms/帧，1-16KB）即可。
   不要把 D26 当成 ASR 的帧大小要求。

【可写路径】
- 探针脚本一律写到【仓库外】的临时目录（例如 c:\Users\Lenovo\.trae-cn\work\ 下），
  【不得】写入仓库任何位置。这是一次性验证脚本，不是项目代码。
- doc/电子规划/p1/gate0-报告/G0-5-报告.md（新建，这是唯一允许写入仓库的产出）
- 测试用的音频样本文件也放临时目录，不进仓库。

【禁止改动 —— 本任务对仓库是只读的】
- 不得修改 ai-python/ 下任何文件，包括 app/core/config.py、app/core/llm.py、
  app/services/asr.py、app/services/tts.py、environment.yml、.env.example
  （本任务只做验证，不做实现。实现是 T2 的工作）
- 不得修改 doc/架构决策记录.md。实测结论【写在报告里】，
  由人确认后再由 AG-ARCH 走正式流程回填 ADR（新增决策号或修订 D10/D18/D19）。
  这是因为模型名变更会连带影响 T2/T3/T6 的实现细节，需要人看过再定。
- 不得修改 contracts/**、database/**、backend-java/**、frontend/**
- 【绝对禁止】把 DASHSCOPE_API_KEY、WorkspaceId、QQ 邮箱授权码或任何密钥
  写入仓库任何文件、写入报告、写入探针脚本的硬编码、或打印到未脱敏的日志。
  ADR §13 第 3 条与 D10 都明确要求密钥只从环境变量读取。
  报告里若需引用密钥，一律写成 sk-****（只保留前 3 位与后 4 位，中间用星号）。
- 不得为了让验证「通过」而改用其他厂商的 API。本任务验证的就是百炼，
  如果百炼不可用，那就是一个需要上报的重大结论，不是需要绕过的障碍。

【动作】
第 0 步：准备
1. 向人索取（或确认已在环境变量中）：DASHSCOPE_API_KEY、业务空间 WorkspaceId
   （若使用新的专属域名格式则必需）、以及百炼账号所在地域（华北2北京 / 新加坡）。
   确认方式：只检查环境变量是否已设置且非空，【不要】把值打印出来。
2. 读 ai-python/app/core/config.py，弄清项目是怎么读这些配置的
   （包括 {WorkspaceId} 占位符替换逻辑、base_url 的默认值、各模型名的配置项名称）。
   探针脚本应尽量复用同样的读取方式，避免"探针能跑但项目跑不了"的假阳性。
3. 确认 dashscope SDK 版本 >= 1.25.6。若未安装或版本过低，
   在【临时虚拟环境】里装，不要动项目的 environment.yml。
4. 实际查阅上方列出的官方文档链接，核对当前最新的模型名清单、接入地址、参数名。
   把查到的信息记进报告（含文档的「更新时间」，官方 ASR 文档标注为 2026-09-28 更新）。

第 1 步：验证 LLM（D10）
5. 用 OpenAI 兼容接口调用 qwen3.8-flash，发一句简单中文对话，记录：
   是否成功、模型名是否被接受、响应内容片段、端到端延迟。
6. 同样验证 qwen3.8-max（复杂推理节点用）。
7. 验证思考模式开关：ADR §2 要求「非推理类节点显式关闭思考模式以控成本与延迟」。
   找出关闭思考模式的实际参数名并验证生效（记录参数名与前后延迟差异）。
8. 验证 JSON Output（结构化输出）能力：让模型返回严格 JSON，
   确认能被 json.loads 解析。T3（意图识别）与 T6（编排的 plan 节点）都依赖这个。
9. 验证 Tool Calls 能力：给一个简单工具定义，确认模型能正确产出工具调用。
   T6 的 exec_tools 节点可能用到（P1落地设计 §5.3 提到可用原生 tool calling 替代手写 plan）。

第 2 步：验证 enable_search（D37，关系 D36 能否成立）
10. 在 OpenAI 兼容接口的请求中传 enable_search: true，
    问一个必须联网才能答对的问题（例如某个近期事件），
    确认返回内容确实包含联网信息。
11. 再验证 forced_search: true（强依赖实时信息时强制搜索）。
12. 【关键判断】若 enable_search 不可用或行为不符合预期，
    立即在报告中标红并上报：这意味着 D37 的 web_search 方案不成立，
    D36「P1 做 6 个工具」需要重新裁决（改走第三方搜索 API 会引入新密钥、
    新计费账号与新选型争议）。这属于必须上报的事项，不要自行找替代方案。
13. 记录 enable_search 是否产生额外费用（官方文档提到联网搜索有单独计费），
    把计费说明的链接与要点写进报告。

第 3 步：验证 ASR（D18）
14. 准备测试音频：录一段中文语音（建议内容「帮我看看桌面上有哪些PDF文件」，
    这正是 P1 的标志性演示语句），或用 ffmpeg 从任意音频转成
    PCM16 / 16kHz / 单声道的 .pcm 文件。
15. 【候选 1：ADR 记录的型号】qwen-audio-3.1-asr-flash-streaming +
    ADR 记录的地址 wss://dashscope.aliyuncs.com/api-ws/v1/inference。
    记录成功或失败（失败要记下完整的错误码与错误消息，特别是是否为
    ModelNotFound / InvalidParameter / 400 等）。
16. 【候选 2：官方文档当前的实时型号】qwen3-asr-flash-realtime +
    wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime
    （把 {WorkspaceId} 替换为真实值）。**这是最可能成功的组合，优先试它**。
17. 【候选 3】官方《非实时语音识别》页面 tab 里那个不带 filetrans 后缀的
    「千问3-ASR-Flash」（型号名待你在控制台确认，可能是 qwen3-asr-flash）。
    若它是【同步】接口且接受本地音频（base64 或 multipart），那它对 P1 的整段上传
    形态反而更简单（不需要 WebSocket 会话管理），值得记录为备选。
18. 【明确不要试】qwen-audio-3.1-asr-flash-filetrans —— 已查证它
    「仅接受公网音频文件 URL、不支持本地文件上传」且为异步轮询模型，
    与本项目架构错配（见上方选型陷阱表）。若为了完整性仍要试一次以留证据，
    可以试，但要在报告里明确标注「已确认不适用及原因」。
    qwen-audio-3.1-asr-flash-message 同理，除非实测发现它是同步的。
19. 若前三个候选都失败，查阅官方「实时语音识别」的模型清单页
    （https://help.aliyun.com/zh/model-studio/real-time-speech-recognition-user-guide），
    列出当前账号下实际可用的全部【实时】ASR 型号，逐个试到成功为止。
    【只在实时分类里找】，不要再回到非实时分类。
20. 对成功的组合，验证以下各项并记录：
    - 手动模式：enable_turn_detection=False，送完音频后调 commit()，
      确认能拿到最终结果（这是 P1 push-to-talk 的形态，D31，【必须验证】）
    - VAD 模式：enable_turn_detection=True + turn_detection_type="server_vad" +
      turn_detection_threshold=0.0 + turn_detection_silence_duration_ms=400
      （这是 P2 的形态，顺便验证一下，为 P2 留下结论）
    - 中间结果事件与最终结果事件是否都能收到，字段名是否为
      response['text'] / response['stash'] / response['transcript']
    - 首字延迟与总耗时（用官方示例里的 Metric 打点方式，或自己计时）
    - 识别准确率：把识别文本与原始语音内容逐字对比，记录错字
    - 【热词与上下文】config.py 里已有 asr_hot_words 与 asr_context_prompt 两个配置项，
      但官方 TranscriptionParams 的签名只有 language / sample_rate / input_audio_format。
      请查证当前型号是否支持热词（非实时系列支持 vocabulary 即时热词与预编译热词表，
      实时系列可能不同），并给出结论：**支持则记录传参方式，不支持则明确说明
      "config.py 的这两个配置项在当前型号下无效"**——这会直接影响 T2 的实现。
21. 【本地通道不归本任务 —— 2026-10-01 改写，依据 ADR v1.7 D40】
    原文此处要求「验证本地兜底（D20）：faster-whisper base」——**该要求已作废**：
    ① faster-whisper 方案被 **D40** 取代；② 本地通道改为 **SenseVoice-Small 独立服务**，
    部署与实测全部归 **Gate 0 G0-7**。
    本任务【不要】安装 `funasr` / `torch` / `faster-whisper`，
    也【不要】在 `ai-python` 环境或任何临时环境里做本地模型实验（那是 G0-7 的范围）。
    本任务只需在第 30 步的【双通道裁决表】里**引用** G0-7 的本地通道指标；
    若 G0-7 尚未完成，就写「本地通道指标待 G0-7 补充」——**【不阻塞本任务验收】**。

第 4 步：验证 TTS（D19）
22. 【先试 ADR 记录的配对】model=qwen-audio-3.1-tts-flash + voice=longanwen_v3.1。
    记录成功或失败（特别注意是否为 InvalidParameter——那通常意味着
    model 与 voice 不同系列）。
23. 【再试官方文档的配对】model=qwen-audio-3.0-tts-flash + voice=longanhuan_v3.6。
    同时留意控制台里是否有 qwen-audio-3.1-tts-flash 系列的其它音色
    （如 longanhuan_v3.x），若 ADR 记的音色名只是版本号写错，优先修正版本号而不是换系列。
24. 若都失败，查阅官方「支持的音色」页面，找出与可用 model 同系列的音色，
    逐个试到成功为止。
25. 【专门验证一次跨系列报错】：故意用一个 model 配一个不同系列的 voice，
    确认返回 InvalidParameter，把完整错误消息记进报告。
    这是 ADR D19 与 §13 反复强调的坑，留下一手证据对后续开发有价值。
26. 对成功的配对，把返回的二进制音频存成文件（临时目录）并实际播放确认能听，
    记录：音频格式（mp3/pcm/wav）、采样率、时长、首包延迟、总耗时。
27. 验证 instruction 参数（用自然语言控制语速与情绪，
    见 ai-python/app/schemas/voice.py 的 VoiceTtsRequest.instruction）是否可用。
    若不可用，记录现象——这会影响 T2 是否保留该字段。

第 5 步：安全与收尾
28. 检查全过程：确认密钥始终只从环境变量读取，探针脚本里没有硬编码，
    日志与报告里已脱敏。执行 git status 确认没有任何 .env 文件或密钥被跟踪，
    确认探针脚本没有写进仓库。
29. 删除临时目录里的音频与密钥相关文件（保留脚本与报告草稿即可）。
30. 撰写执行报告，必须包含一张【实测结论表】，形如：

    | 能力 | ADR 记录值 | 实测可用值 | 是否一致 | 接入地址 | 实测指标 |
    |---|---|---|---|---|---|
    | LLM 对话 | qwen3.8-flash | ? | ? | ? | 延迟 ?ms |
    | LLM 推理 | qwen3.8-max | ? | ? | ? | 延迟 ?ms |
    | ASR 云端通道（D18） | qwen-audio-3.1-asr-flash-streaming | ? | ? | ? | 首字 ?ms，准确率 ? |
    | ASR 本地通道（D40） | （非本任务）SenseVoice-Small | 见 G0-7 | — | 本地 HTTP | 见 G0-7 |
    | TTS | qwen-audio-3.1-tts-flash + longanwen_v3.1 | ? | ? | ? | 首包 ?ms |
    | 联网搜索 | enable_search | ? | ? | ? | 是否额外计费 |

    并在表下**另补一张【双通道裁决表】**（D40 要求），交给下游拍板：

    | 通道 | 首字延迟 | 准确率 | 是否额外计费 | 能否离线 | 依据报告 |
    |---|---|---|---|---|---|
    | 云端（百炼实时型号） | ? ms | ? | ? | 否 | 本报告 §六 |
    | 本地（SenseVoice-Small） | 见 G0-7 | 见 G0-7 | 否 | 是 | G0-7 报告 |
    | **建议主通道** | ?（写明理由，但**【不要自己改 config】**） | | | | |

31. 在报告末尾给出【ADR 回填建议】：若实测值与 ADR 记录不一致，
    明确写出 D10/D18/D19 应改成什么，并列出连带影响
    （哪些代码文件的哪些配置项、哪些文档段落需要同步改）。
    【但不要自己去改 ADR】，交人确认。

【验收标准】
- [ ] LLM：qwen3.8-flash 与 qwen3.8-max 各有一次成功调用，附响应片段与延迟
- [ ] LLM：思考模式关闭参数已找到并验证生效，记录了参数名
- [ ] LLM：JSON Output 与 Tool Calls 两项能力均已验证，附实际请求与响应
- [ ] enable_search 与 forced_search 的可用性有明确结论（可用/不可用），
      若不可用则已标红上报
- [ ] ASR：至少一个型号 + 地址组合验证成功，且【手动模式（commit）】验证通过
- [ ] ASR：ADR 记录值与官方文档值都实际试过，两者的结果都有记录
      （包括失败的完整错误码与消息）
- [ ] ASR：首字延迟、总耗时、识别准确率有实测数字
- [ ] 报告含 **【双通道裁决表】**（云端列填实测数字；本地列若 G0-7 未完成则标注「待 G0-7」）
- [ ] 本任务 **未安装 / 未运行** `funasr`、`torch`、`faster-whisper`，
      也未改动 `ai-python` 环境（D40 把本地通道划给 G0-7）
- [ ] TTS：至少一个 model + voice 配对验证成功，音频已实际播放确认可听
- [ ] TTS：跨系列配对返回 InvalidParameter 已复现并记录完整错误消息
- [ ] dashscope SDK 版本已确认 >= 1.25.6，记录了实际版本
- [ ] 探针脚本与音频样本【全部在仓库外】，git status 证明仓库无新增文件
      （唯一例外是报告本身）
- [ ] 报告中的密钥全部脱敏（sk-**** 形式）
- [ ] 报告含【实测结论表】与【ADR 回填建议】两部分
- [ ] 未修改仓库内任何既有文件（附 git status 输出）

【上报条件 —— 命中任一条立即停止并上报】
- enable_search 不可用（直接动摇 D36/D37）
- ADR 记录的 ASR 型号与官方文档的型号【都】不可用，需要重新选型
- ADR 记录的 TTS model+voice 配对与官方文档的配对【都】返回 InvalidParameter
- 需要开通额外服务、申请新权限或产生新的计费项才能继续
- DASHSCOPE_API_KEY 无效、额度不足、或账号未开通语音服务
- 官方文档的接入地址需要 WorkspaceId 但无法获取该值
- 手动模式（enable_turn_detection=False + commit）不工作——
  这会直接动摇 D31「P1 用 HTTP 整段上传」的可行性
- 任何情况下都【不得】自行更换厂商、自行修改 ADR、或自行把探针脚本提交进仓库

【执行报告格式】
# G0-5 执行报告
## 一、结论（一句话：三条链路是否全部可用 / 哪条不可用）
## 二、实测结论表（上方第 30 步的表格）
## 三、ADR 记录值 vs 官方文档值 vs 实测值 的三方对照与差异分析
## 三之二、ASR 选型结论：明确说明【未采用】filetrans / message 的原因（异步 + 仅接受公网 URL）
## 三之三、双通道裁决表（D40：云端 vs 本地 SenseVoice，主通道建议与理由）
## 四、LLM 验证明细（含思考模式参数名、JSON Output、Tool Calls）
## 五、enable_search 验证明细（含计费说明）
## 六、ASR 验证明细（含手动模式与 VAD 模式、各事件的字段名、延迟与准确率）
## 七、TTS 验证明细（含跨系列报错的实际错误消息）
## 八、本地通道（SenseVoice-Small）对接说明（本任务不实施，仅引用 G0-7 结论；D40）
## 九、ADR 回填建议（D10/D18/D19 应改为什么，连带影响哪些文件）
## 十、安全自查（密钥脱敏、仓库无新增文件、git status 输出）
## 十一、遗留问题与需人确认事项
````

---

## G0-6 · 锁定 Python 环境

````markdown
【任务编号】G0-6
【智能体角色】AG-INFRA（环境与数据）
【驱动者】成员 C

【任务目标】
让 conda 环境可复现、可创建，并清掉两个已废弃的依赖。
现状问题：ai-python/environment.yml 里所有依赖【一个版本号都没有】
（fastapi / uvicorn / langgraph / langchain / pydantic / httpx 等全部裸写），
在「四个人 + 多个智能体」的环境下这意味着每个人的环境都不一样，
出了问题无法复现。同时它还残留着 langchain-sandbox（Pyodide 方案，已按 ADR §11.1 废弃）
与 playwright（P1 不需要，D37 定 P2 才随联网沙箱引入）。

【权威依据】
1. doc/架构决策记录.md **v1.7** —— D9（conda 环境 verbot / Python 3.13 / conda-forge 为主）、
   §2 技术栈与版本锁定（LangGraph 要求 conda-forge 1.2.11+）、
   **D40（本地语音通道改为 SenseVoice-Small 独立服务，主环境不得引入 funasr/torch，
   faster-whisper 作废）**、D15/D27/D37（沙箱与抓取方案的阶段归属）、§11.1
2. doc/电子规划/p1/P1落地设计.md —— §十「环境依赖变更」给出了本任务的【完整增删清单】，
   这是直接执行依据
3. ai-python/environment.yml 现有内容（含文件末尾已写好的三级降级预案）
4. ai-python/requirements.txt —— 若存在，需与 environment.yml 保持一致或明确其定位
5. G0-5 的执行报告 —— dashscope 的最低版本要求（>= 1.25.6）与实测可用的模型信息

【已裁决，直接采用】
- Python 版本固定 3.13，conda 环境名固定 verbot（D9）。不得降级到 3.12，
  除非触发文件末尾的三级降级预案且已上报。
- conda 段必须全部写在 pip 段之前（environment.yml 的注释已说明这个约束，
  顺序错了 conda 会忽略 pip 段或求解异常）。
- 包来源原则：优先 conda-forge（含解释器与原生依赖），仅 PyPI 有 wheel 的走同环境 pip
  （dashscope、chromadb、redis 等）。
- 【D40 硬约束】本地语音通道是**独立服务**，**不在**本环境内。因此：
  `environment.yml` 里**不得**出现 `funasr`、`torch`、`torchaudio`、`modelscope`、`faster-whisper`
  中的任何一个；本环境与语音模型彻底解耦。若求解过程中某个包**间接**拉入 `torch`
  （例如某 NLP 库），必须在上报条件命中时停止并上报，不要默默接受。

【可写路径】
- ai-python/environment.yml
- ai-python/requirements.txt（若需要与 environment.yml 对齐或标注其定位）
- doc/电子规划/p1/gate0-报告/G0-6-报告.md（新建）

【禁止改动】
- 不得修改 python=3.13 与 name: verbot
- 不得调整 channels（保持 conda-forge）与 variables 段
  （PYTHONUTF8 / PYTHONIOENCODING 是为解决 Windows 中文路径与编码问题，必须保留）
- 不得删除文件末尾的三级降级预案注释（那是遇到求解冲突时的操作指引，有价值）
- 不得修改 ai-python/app/ 下任何代码文件
- 不得修改 ai-python/.env 或 .env.example
  （.env.example 需要新增 4 个变量占位，但那是 T5 / AG-INFRA 在 P1 Wave 1 的工作，
   本任务不做，避免与 G0-2 的第 11 步撞车。若你判断需要现在做，先上报）
- 不得引入 ADR §2 技术栈表之外的新框架级依赖

【已知陷阱】
1. 【faster-whisper 必须移除，且不要换成 funasr】`environment.yml` 第 52 行现有
   `faster-whisper>=1.0`，其注释写「本地 ASR 断网兜底」——**该方案已被 ADR v1.7 的 D40 作废**。
   本地语音通道改为 **SenseVoice-Small 独立 HTTP 服务**（由 G0-7 部署），
   与主 conda 环境**物理隔离**。因此：
   - 【移除】`faster-whisper`（它在 conda-forge 上本来也没有包，只能走 pip）；
   - 【不要】把它换成 `funasr` / `torch` / `modelscope` 等任何本地推理依赖；
   - 在注释里写明「本地 ASR 已改为独立服务，见 ADR D40 与 Gate 0 G0-7」，
     避免以后有人以为漏了兜底。
2. langchain-sandbox 是 Pyodide 方案的包，ADR §11.1 已明确废除该方案
   （doc/安全沙箱设计.md §2.1 给了四条废弃理由）。移除它。
   注意 environment.yml 里它现在在 pip 段，移除时不要误删相邻的包。
3. playwright 移除的理由是 D37：P1 的 web_scrape 用 httpx 直抓，
   Playwright 渲染型抓取属 P2 且要跑在 D27 的联网沙箱容器里。
   移除后要在注释里写明「P2 随联网沙箱重新引入」，避免以后有人以为漏了。
4. chromadb 虽然在 environment.yml 里，但按 D38 它的功能实现推到 P3。
   【依赖保留】（因为 ADR D12 说 ChromaDB 从 P0 引入，且 services/vector_store.py 已存在），
   只是 P1 不会用到。在注释里标明这一点，避免有人以为可以删。
5. 锁版本时不要凭记忆写版本号。每个包的版本都应该来自实际求解结果
   （conda list --explicit 或 pip freeze），或者官方文档的明确建议
   （如 langgraph 的 1.2.11+ 下界来自 ADR §2、dashscope 的 1.25.6 下界来自官方文档）。
   写一个不存在或互相冲突的版本号，比不写版本号危害更大。
6. numpy 在 conda 段，而 chromadb 在 pip 段也可能拉 numpy，容易出现版本冲突。
   若求解失败，按文件末尾的三级降级预案处理并记录。
7. 环境创建可能很慢（几分钟到十几分钟），尤其首次求解。
   用后台方式跑并耐心等待，不要中途 kill 然后重试——那样永远跑不完。
8. 【conda 装在哪 —— 不在 PATH 上】本机用的是 **Anaconda Desktop**，CLI 是
   **micromamba 2.8.0**，位置：
   `C:\Users\Lenovo\AppData\Local\Programs\anaconda-desktop\resources\micromamba.exe`
   （root prefix = `C:\Users\Lenovo\AppData\Roaming\mamba`）。
   **`conda` / `micromamba` 都不在 PATH 里** —— 直接敲 `conda` 会提示找不到命令，
   这不是没装。请把本卡的命令换成 micromamba 等价形式，例如：
   `& "<上面的完整路径>" create -y -n verbot -f ai-python/environment.yml`
   `& "<上面的完整路径>" list -n verbot`
   `& "<上面的完整路径>" run -n verbot python -c "..."`
   **报告里必须写明你实际执行的完整命令**（含那个长路径），其余三人要照抄。
9. 【`verbot` 环境已存在，且不是从本 environment.yml 建的】实测已有一个 env 名为 `verbot`
   （`C:\Users\Lenovo\.conda\envs\verbot`，Python 3.13.15，**249 个包**），
   里面 `fastapi / langgraph 1.2.11 / langchain / dashscope 1.27.6 / chromadb / redis /
   pydantic-settings / pymysql / httpx` 等已在，
   但**含 `faster-whisper 1.2.1`、`playwright 1.62.0`、`ctranslate2 4.7.1 (cuda128)`**——
   这三个正是本卡要移除的。它**不含** torch / funasr / modelscope（D40 约束满足）。
   按【动作】3 的要求，**必须先删再从零重建**（`remove -n verbot` 再 create），
   否则「从零创建成功两次」这条验收无从谈起。
   **人已确认（2026-10-01）：该环境仅供本项目使用，可直接删除重建，无需再问。**

【动作】
1. 读 environment.yml 全文与 G0-5 报告，弄清当前依赖清单与 dashscope 的版本下界。
2. 按 P1落地设计 §十 的清单执行增删：
   【移除】langchain-sandbox（Pyodide 方案已废弃，ADR §11.1）
   【移除】playwright（P1 不做渲染型抓取，D37；注释标明 P2 随联网沙箱重新引入）
   【移除】**faster-whisper**（D40 已作废该方案；本地 ASR 改走独立服务，见 G0-7。
                   注释标明「本地 ASR = SenseVoice 独立服务，不在本环境内」）
   【新增，pip 段】websockets（dashscope 原生 WS 通道需要）
   【新增，pip 段】python-multipart（FastAPI 处理表单/文件上传必需，
                   voice 接口若改用 UploadFile 会用到）
   【新增，pip 段】selectolax（web_scrape 的 HTML 解析，比 BeautifulSoup 快很多；
                   若求解有问题可改用标准库 html.parser 并说明）
   【不加】silero-vad（VAD 属 P2，ADR §9.5）
   【不加】任何音频采集库（P1 是浏览器采集后整段上传，D31，Python 侧不需要采音）
   【不加】funasr / torch / torchaudio / modelscope（D40 硬约束，见【已裁决】段）
3. 执行 conda env create -f ai-python/environment.yml（若环境已存在，
   先 conda env remove -n verbot 再创建，确保是从零验证）。
   完整记录求解过程与是否出现冲突。若冲突，按文件末尾的三级降级预案逐级处理，
   每级都记录尝试结果。
4. 环境创建成功后，导出实际解析出的版本：
   conda list -n verbot --explicit > 临时文件
   conda activate verbot 后 pip freeze > 临时文件
5. 依据第 4 步的【实际结果】回填 environment.yml 的版本号。原则：
   - 关键框架锁到次版本（如 fastapi=0.1xx、uvicorn=0.3x、pydantic=2.x）
   - langgraph 必须满足 >= 1.2.11（ADR §2 的下界），锁到实际解析出的版本
   - dashscope 必须 >= 1.25.6（官方文档下界），锁到实际版本
   - chromadb / redis / httpx / sqlalchemy / pymysql 锁到实际版本
   - numpy / psutil / pypdf / python-docx / openpyxl 锁到实际版本
   - 对每个锁定值在旁边加简短注释说明依据（实测解析 / ADR 下界 / 官方下界）
6. 回填后【重新创建一次环境】验证锁定值确实可求解
   （conda env remove -n verbot 然后 conda env create -f ...）。
   这一步不能省——第 5 步写进去的版本号有可能互相冲突。
7. 在新环境里跑导入自检：
   python -c "import fastapi, uvicorn, langgraph, langchain, dashscope, chromadb, redis, httpx, psutil, pypdf, docx, openpyxl, sqlalchemy, pymysql, websockets, selectolax; print('all ok')"
   注意 python-docx 的导入名是 docx，不是 python_docx。
8. 跑项目现有测试：在 ai-python 目录下 pytest。必须保持 39 个用例全通过。
9. 导出 conda list --explicit 的完整结果，存为
   doc/电子规划/p1/gate0-报告/G0-6-环境锁定.txt（作为四人环境可复现的基线存档）。
10. 检查 ai-python/requirements.txt：若它与 environment.yml 内容重叠，
    要么同步更新，要么在其顶部注明定位（例如「仅为不便使用 conda 的场景提供 pip 回退，
    权威清单是 environment.yml」）。不要留两份互相矛盾又都不权威的清单。
11. 撰写执行报告。

【验收标准】
- [ ] environment.yml 中已无 langchain-sandbox，且移除处有注释说明废弃依据（ADR §11.1）
- [ ] environment.yml 中已无 playwright，且注释标明「P2 随联网沙箱重新引入（D27/D37）」
- [ ] environment.yml 中已无 **faster-whisper**，且注释标明「本地 ASR 已改为独立服务（D40 / G0-7）」
- [ ] environment.yml 中 **无** `funasr` / `torch` / `torchaudio` / `modelscope`（D40 硬约束）
- [ ] 已新增 websockets、python-multipart、selectolax（或说明改用标准库的理由）
- [ ] 未新增 silero-vad 与任何音频采集库
- [ ] python=3.13、name: verbot、channels、variables 段、末尾降级预案注释均未改动
- [ ] 关键依赖（fastapi/uvicorn/langgraph/langchain/dashscope/chromadb/redis/httpx/
      sqlalchemy/pymysql/numpy/psutil/pypdf/python-docx/openpyxl）全部有确切版本号，
      且每个版本号旁有依据注释
- [ ] langgraph 版本 >= 1.2.11（ADR §2 下界），dashscope 版本 >= 1.25.6（官方下界）
- [ ] conda env create 从零创建成功【两次】（第 3 步与第 6 步各一次），附两次输出
- [ ] 第 7 步的导入自检输出 all ok
- [ ] pytest 结果为 39 passed，附输出末尾
- [ ] G0-6-环境锁定.txt 已生成，含 conda list --explicit 的完整输出
- [ ] requirements.txt 与 environment.yml 无矛盾（已同步或已注明定位）
- [ ] 未修改 ai-python/app/ 下任何文件（附 git status 证明）

【上报条件】
- 三级降级预案全部用尽仍无法创建环境（含降级到 Python 3.12 也不行的情况）
- langgraph 在 conda-forge 上的可用版本低于 1.2.11（与 ADR §2 冲突，需重新裁决）
- dashscope 的最新版本低于 1.25.6，或装上了但缺少
  dashscope.audio.qwen_omni 模块（G0-5 依赖它）
- numpy / chromadb 之间存在无法调和的版本冲突
- 某个依赖**间接**拉入 `torch` 或 `nvidia-*` 系列包（违反 D40 的"主环境与语音模型解耦"，
  会使环境体积暴涨），需上报后再决定是否替换该依赖
- pytest 出现失败（说明环境变更影响了既有代码）
- 需要引入 ADR §2 技术栈表之外的新依赖才能跑通
- G0-5 的结论显示 dashscope 需要与本清单不同的版本

【执行报告格式】
# G0-6 执行报告
## 一、结论
## 二、依赖增删明细（包名 → 动作 → 依据的决策号）
## 三、版本锁定表（包名 → 锁定版本 → 依据：实测/ADR下界/官方下界）
## 四、环境创建过程（两次创建的完整输出，含是否触发降级预案）
## 五、导入自检与 pytest 结果
## 六、requirements.txt 的处理方式
## 七、遗留问题与需人确认事项
## 八、git diff / git status 原始输出
````

---

## G0-7 · 部署本地语音通道（SenseVoice-Small 独立服务）

````markdown
【任务编号】G0-7
【智能体角色】AG-INFRA（环境与数据）+ 人（**权重已预下载、设备已定走 GPU**；人只需确认部署目录）
【驱动者】成员 C

【为什么会有这个任务】
ADR v1.7 新增决策 **D40**：本地语音通道**不再是"兜底"**，而是与云端通道（D18）**地位对等的一条通道**；
模型由 faster-whisper 改为 **SenseVoice-Small**；且**不以 Python 库形式装进 `ai-python` 主环境**，
而是部署为**独立 HTTP 服务**。本任务负责把它跑起来、测出指标，供"谁是主通道"的裁决使用。

【任务目标】
1. 在 **`ai-python` 主 conda 环境之外**（独立进程 / 独立 conda 环境 / 独立目录）
   部署 SenseVoice-Small 推理服务，对外暴露 **OpenAI 兼容**的
   `POST /v1/audio/transcriptions`，输入 16kHz 单声道 PCM/WAV，输出文本。
2. 用与 G0-5 **完全相同**的测试音频与参考文本，实测
   **首字延迟、整段耗时、识别准确率、GPU 显存 / CPU / 内存占用、P50/P95**。
3. 把结果填进【双通道裁决表】（与 G0-5 的云端指标并列），给出**主通道建议 + 理由**。
4. 记录服务地址与端口，**建议**一个 `asr_local_base_url` 值供 T5 写入 `.env.example`。
   （**不要自己改 `config.py`**，那是 T0 的范围。）

【已完成的准备工作（2026-10-01 由规划方代做；**不计入本任务工期，也不要重做**）】
- **权重已下载完毕**，不必再向人确认「是否下载」。落盘位置（ModelScope 官方缓存，**在仓库外**）：
  `C:\Users\Lenovo\.cache\modelscope\models\iic--SenseVoiceSmall\snapshots\master`
  实测 20 个文件 / 合计 **896.5 MiB（≈940 MB）**，其中 `model.pt` 892.92 MiB；
  `configuration.json`、`config.yaml`、`chn_jpn_yue_eng_ko_spectok.bpe.model`、
  `tokens.json`、`am.mvn` 均已齐全。`AutoModel(model="iic/SenseVoiceSmall")` 与
  `funasr-server --model sensevoice` 会命中同一缓存，**不会重复下载**。
- **下载用的独立环境已建雏形**：`C:\Users\Lenovo\verbot-asr\.venv`（Python 3.12.10，
  **仅装了 modelscope**）。它**不含** funasr / torch —— 本任务仍须另建真正的推理环境。
- 因此本任务可**直接从【动作】3 开始**。

【权威依据】
1. doc/架构决策记录.md **v1.7** —— **D40**（本任务的直接依据）、§15 第 23 条、
   D18（云端通道）、D20（"兜底默认关闭"语义保留）、D31（P1 整段上传）
2. doc/电子规划/p1/P1落地设计.md —— §3.3 ASR 实现（云端通道部分）
3. ai-python/environment.yml ——【只读】，确认它**没有** funasr/torch（G0-6 的产出）
4. ai-python/app/services/asr.py 与 app/core/config.py ——【只读】，
   弄清 T2 将来会怎么调本地通道、`asr_*` 配置项叫什么
5. G0-5 的执行报告 —— 云端通道实测指标（用于对比）

【候选实现（按推荐度排序，选一个跑通即可）】
| 方案 | 形态 | 优点 | 风险 |
|---|---|---|---|
| **A. 官方 `funasr-server`（首选）** | 独立 conda 环境里装 `funasr` + **CUDA 版 torch**，跑 `funasr-server --model sensevoice --device cuda`——**官方自带** OpenAI 兼容 `POST /v1/audio/transcriptions`，**不必自己写 FastAPI 封装** | 一行起服务、官方维护、接口形态与 D40 **完全一致**，省掉自封装一层；`funasr audio.wav --model sensevoice` 还能先离线验一遍 | 默认监听 **8000**——那是本项目 FastAPI 的端口，**必须用 `--port` 改**；依赖 funasr + **CUDA 版 torch（独立环境约 3-5GB）** |
| B. `funasr` + FastAPI 自封装 | 独立环境装 funasr + torch(CPU)，自己包一层 OpenAI 兼容接口 + 线程池 | 可控性最高，便于加日志/鉴权 | 多写一层代码；线程池与**标签清理**都要自己做（A 已内建） |
| C. 官方 `runtime/llama.cpp`（GGUF 纯二进制） | `FunASR/tree/main/runtime/llama.cpp` 的预编译二进制 + 量化权重，**无需 GPU、无需 Python**，内置 VAD | **完全不引入 Python 依赖**，体积小、启动快、CPU 友好 | Windows 侧预编译产物需现场确认可用 |
| D. 其他 OpenAI 兼容 ASR 服务 | 任意 | — | 需重新核对底层是否真是 SenseVoice |

**首选 A**（官方已提供 OpenAI 兼容端点，与 D40 文字完全贴合、代码量最小）；
若 A 的独立环境体积不可接受，再试 **C**（官方 GGUF 二进制，连 Python 都不需要）。
**不要**换成 Whisper-large 之类的其他大模型——那与本决策无关。

【模型与参数】
- 模型：**SenseVoice-Small**，ModelScope 仓库名 **`iic/SenseVoiceSmall`**（已核对，就是这个）。
  权重合计约 **940MB**（量化版更小）；许可 **Apache License 2.0**，本项目可用。
- **不要**默认使用 `Fun-ASR-Nano-2512`（830M，需 `trust_remote_code=True`：供应链风险 + 推理更慢）。
  若确要把它作为**第三档对照**评测，必须上报并在报告中单列，不得默认启用。
- 语言固定中文：SenseVoice 的参数取值是 **`"zh"`**，**不是** `"中文"`
  （官方也支持 `"auto"/"en"/"yue"/"ja"/"ko"/"nospeech"`，本任务只用 `"zh"`）。
  这与 `config.py` 的 `asr_language="zh"` 一致。
- **禁止 `trust_remote_code=True`**：它会执行远端仓库自带的 `model.py`。
  若某模型非它不可，**停止并上报**。
- `device` 用 **`"cuda"`**（**人已于 2026-10-01 明确要求走 GPU**）。
  【实测事实】本机为 **NVIDIA GeForce RTX 3080 Laptop GPU（16 GiB / 驱动 610.88）**，
  与 ADR §2 的记载一致。三条硬要求：
  ① **必须装 CUDA 版 torch** —— 装 CPU 版会让 `device="cuda"` 失败或静默退回 CPU
     （见【已知陷阱】11），装完必须验证 `torch.cuda.is_available()` 为 `True`；
  ② 设备写 `"cuda"` 即可，**不要把 `"cuda:0"` 这类设备序号当模板照抄**（本机只有一块卡）；
  ③ 报告里给出 `torch.cuda.is_available()` 的**原文输出** + 推理时**显存占用**（`nvidia-smi` 快照）。
  16 GiB 显存后续还要容纳本地 LLM 兜底；SenseVoice-Small 占用很小（数百 MB 量级），
  但仍请记录实测值，供 ADR 判断余量。
- 建议开启 `use_itn=True`（逆文本正则化，把"三点五"转成"3.5"），与 P1 演示语句更匹配。
- 【输出含富文本标签 —— 必读】SenseVoice 的**原始输出带标签**，形如
  `<|zh|><|NEUTRAL|><|Speech|><|woitn|>文本`（语种 LID / 情感 SER / 事件 AED / ITN 四个前置嵌入）。
  **必须**经官方 `rich_transcription_postprocess()` 清成纯文本后才能对外返回。
  官方 `funasr-server`（方案 A）**已内建**这一步；若走方案 B 自封装，**必须自己调**。
  标签若混进 `AsrResult.text`，会污染前端展示，也会打乱 T2 的断言。

【可写路径】
- 服务端一切文件放到【仓库外】（例如 `C:\Users\Lenovo\verbot-asr\`，
  或临时目录下的子目录）。**不得**写入仓库。
- doc/电子规划/p1/gate0-报告/G0-7-报告.md（新建，唯一允许写入仓库的产出）
- `asr_local_base_url` 的**建议值**写在报告里即可；写进 `.env.example` 是 T5 的工作。

【禁止改动 —— 本任务对仓库是只读的】
- 不得修改 `ai-python/` 下任何文件（含 `environment.yml`、`app/core/config.py`、
  `app/services/asr.py`、`.env.example`）。本任务只部署与实测。
- **不得把 `funasr` / `torch` 装进 `verbot` 主环境**——这是 D40 的核心约束。
  任务结束前必须跑 `conda list -n verbot | Select-String -Pattern "torch|funasr"`，
  期望**无输出**，并把该命令的实际输出记进报告。
- 不得修改 `doc/架构决策记录.md`、`contracts/**`、`database/**`、
  `backend-java/**`、`frontend/**`。
- 不得修改 `scripts/**`（含 `docker-compose.yml`；本任务的服务**不进** compose）。
- 【绝对禁止】把任何密钥写入仓库、报告或服务代码。本任务本不需要密钥，
  但若你顺带调云端做对比，密钥只能从环境变量读，报告里脱敏为 `sk-****`。

【已知陷阱】
1. 【事件循环阻塞】`AutoModel.generate()` 是**同步阻塞**调用。即使把服务包成 FastAPI，
   也**必须**用 `await run_in_threadpool(...)` 或把路由写成 `def`（FastAPI 会自动放线程池），
   **不要**写成 `async def` 里直接调同步 `generate()`——那样一次推理就能把整个服务卡死。
   这正是 D40 要求"独立服务"的第二个理由。
2. 【一次构建、全局复用】`AutoModel(...)` 加载模型很慢（数秒到数十秒）。
   **必须在服务启动时构建一次并全局复用**，不要每次请求都重新 `AutoModel(...)`。
3. 【输入格式】服务对外只收 **16kHz / 16bit / 单声道 PCM 或 WAV**；
   客户端给 mp3/webm 时先用 ffmpeg 转：
   `ffmpeg -i in.webm -ar 16000 -ac 1 -f s16le out.pcm`
   接口里要**明确报错**而不是静默识别失败。
4. 【首次下载慢】权重首次拉取可能几分钟到十几分钟，属正常，不要 kill 后反复重试。
5. 【热词】SenseVoice-Small **不直接支持** `asr_hot_words` 那种热词传参
   （那更像 Paraformer / 非实时系列的 `vocabulary` 能力）。
   实测确认后必须在报告里明确写：**"`config.py` 的 `asr_hot_words` 与 `asr_context_prompt`
   对本地通道无效"**——这会直接影响 T2 的实现，**不要含糊其辞**。
6. 【不要与 8000/8080/3306/6379/8001 抢端口】建议用 10095 之类的高位端口，
   并在报告里写明确认过的端口（附 `netstat -ano | Select-String <port>` 的输出）。
   ⚠ **官方 `funasr-server` 默认监听 `localhost:8000`**——正好撞上本项目 FastAPI，
   **必须**显式 `--port 10095`（或别的高位端口）把默认值覆盖掉，否则你自己的服务起不来。
7. 【服务不是常驻交付物】本任务只要求"能按文档一键启动"（启动脚本 + README 片段放仓库外），
   不要求开机自启、不要求容器化。
8. 【响应体取 `text` 字段】OpenAI 兼容端点返回的是 `{"text": "..."}`，不是裸字符串，
   也不是百炼那种 `output.sentence.text` 结构。G0-7 报告里请把**真实响应 JSON 原文**贴出来，
   T2 要照它写解析代码。同时确认 `model` 字段该填什么（官方示例用 `sensevoice`）。
9. 【conda 装在哪 —— 不在 PATH 上】本机用 **Anaconda Desktop**，CLI 是
   **micromamba 2.8.0**：
   `C:\Users\Lenovo\AppData\Local\Programs\anaconda-desktop\resources\micromamba.exe`
   （root prefix = `C:\Users\Lenovo\AppData\Roaming\mamba`）。它**不在 PATH 上**，
   直接敲 `conda` 会提示找不到命令，**这不是没装**。
   若按方案 A 建独立环境，用：
   `& "<上面的完整路径>" create -y -n verbot-asr python=3.12`
   `& "<上面的完整路径>" run -n verbot-asr pip install -U funasr`
   权重缓存 `C:\Users\Lenovo\.cache\modelscope` 与环境无关，**任何环境都直接命中，不要重下**。
   报告里写明你实际执行的完整命令（含那个长路径）。
10. 【不要误删 `verbot` 主环境】本机已存在 `verbot`（`C:\Users\Lenovo\.conda\envs\verbot`）。
   **本任务不碰它**——那是 G0-6 的范围。本任务只新建仓库外的 `verbot-asr` 之类独立环境。
   唯一例外是收尾时用 `list -n verbot` 复验它没有 torch/funasr（见【验收标准】）。
11. 【走 GPU 就必须装 CUDA 版 torch】`pip install torch` 默认装的是 **CPU 版**，
   `device="cuda"` 会失败或静默退回 CPU。装 CUDA 版：
   `& "<micromamba 完整路径>" run -n verbot-asr pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128`
   （cu12x 与驱动 610.88 兼容；若该索引不可达，改用 conda 段 `pytorch-cuda`，并在报告里写明）。
   装完**必须**验证并把原文记进报告：
   `& "<micromamba 完整路径>" run -n verbot-asr python -c "import torch;print(torch.cuda.is_available(), torch.version.cuda, torch.cuda.get_device_name(0))"`
   期望 `True` + 一个 CUDA 版本号 + 卡名。
   另：`funasr-server` 的设备参数写法以实际 `--help` 为准，先确认再写进启动脚本。
   显存基线：推理前后各记一次 `nvidia-smi`。

【动作】
1. 读 ADR 的 D40 与 §15 第 23 条、`P1落地设计` §3.3、`config.py` 的 `asr_*` 配置项，
   确认 T2 将来期望的调用形态（尤其 `asr_local_base_url` 应该是什么形状）。
2. 【下载与设备都已定】权重**已经下好**（见上方【已完成的准备工作】），
   设备**已定走 GPU**（人于 2026-10-01 拍板）。「是否下载」「用 CPU 还是 GPU」都不必再问，
   只剩「装在哪个目录」可自行选在仓库外（建议 `C:\Users\Lenovo\verbot-asr\`）。
   然后从第 3 步继续。
3. 按【候选实现】选 A（官方 `funasr-server`）搭建**独立**环境，把依赖清单与版本号记进报告。
   本机 conda 是 Anaconda Desktop 的 **micromamba**（**不在 PATH**，见【已知陷阱】9），
   命令形如：
   `& "<micromamba 完整路径>" create -y -n verbot-asr python=3.12`
   `& "<micromamba 完整路径>" run -n verbot-asr pip install -U funasr`
   `& "<micromamba 完整路径>" run -n verbot-asr pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128`
   **不是**往 `verbot` 里装。启动服务时形如
   `funasr-server --model sensevoice --device cuda --port 10095`（**端口必须显式指定**）。
4. 启动服务，验证 `POST /v1/audio/transcriptions` 可被 OpenAI 客户端风格调用
   （`file` + `model` 两个字段），返回 `{"text": ...}`；并确认返回文本**已无** `<|...|>` 标签。
5. 准备与 G0-5 **完全相同**的测试音频（同一段中文语音，建议句：
   「帮我看看桌面上有哪些PDF文件」），分别测：
   - 首字延迟、整段耗时
   - 识别准确率（逐字对比，记录错字）
   - 空闲与推理时的 **GPU 显存** / CPU / 内存占用
   - 连续 5 次调用的 P50 / P95（避免单次偶然值）
6. **断网测试**：临时断开网络后（或改 hosts 屏蔽外网）再调一次，
   确认本地通道**仍可用**——这是本地通道存在的核心价值，必须给出证据。
   测完**立即恢复网络**并在报告里说明已恢复。
7. 再次确认主环境干净：
   `conda list -n verbot | Select-String -Pattern "torch|funasr"` → 期望无输出。
8. 填写【双通道裁决表】：云端列引用 G0-5 的实测数字，本地列填本任务数字，
   给出**主通道建议 + 理由**（例：演示现场网络不稳 → 建议 local；
   追求准确率与热词 → 建议 cloud）。
   **只给建议，不要自己改 `asr_provider` 的默认值**。
9. 撰写执行报告。

【验收标准】
- [ ] 服务可一键启动，`POST /v1/audio/transcriptions` 返回正确文本（附**真实响应 JSON 原文**）
- [ ] 返回文本**已无** `<|...|>` 语种/情感/事件标签（附清理前后对照）
- [ ] 服务端口**不是 8000**（已显式覆盖官方默认值，附 `netstat` 证据）
- [ ] 模型确认为 **SenseVoice-Small**，记录仓库名 `iic/SenseVoiceSmall`、权重体积与许可
- [ ] 语言参数为 `zh`；`device` 为 **`cuda`**，且 `torch.cuda.is_available()` 返回 **`True`**
      （附原文输出，不得只贴代码）；**未使用 `trust_remote_code=True`**
- [ ] **推理时显存占用已实测**（附推理前后 `nvidia-smi` 快照）
- [ ] 模型对象在启动时**构建一次**并复用（附代码片段证明）
- [ ] 推理调用**未阻塞**事件循环（附代码片段证明用了线程池或同步路由）
- [ ] 首字延迟 / 整段耗时 / 准确率 / **GPU 显存** / CPU 内存 / P50 / P95 均有实测数字
- [ ] **断网后仍可识别**，附证据，且已恢复网络
- [ ] `conda list -n verbot | Select-String "torch|funasr"` 输出为空
      （主环境未被污染，D40 核心约束）
- [ ] 报告含【双通道裁决表】与**主通道建议 + 理由**
- [ ] 明确写出「`asr_hot_words` / `asr_context_prompt` 对本地通道是否有效」的结论
- [ ] 建议的 `asr_local_base_url` 值已给出（含端口占用确认输出）
- [ ] 【服务端一切文件均在仓库外】，`git status` 证明仓库只新增了报告
- [ ] 未修改 `ai-python/`、`scripts/`、`contracts/`、`database/`、
      `backend-java/`、`frontend/`

【上报条件 —— 命中任一条立即停止并上报】
- 部署 SenseVoice **必须** `trust_remote_code=True` 才能跑通
- 部署过程**必须**把 `torch`/`funasr` 装进 `verbot` 主环境才能完成（与 D40 硬冲突）
- 权重下载失败、体积远超预期（> 2GB）、或需要付费/申请权限
- **CUDA 版 torch 装不上**，或 `torch.cuda.is_available()` 为 `False`（走 GPU 的前提不成立）
- **显存不足**，无法同时容纳 SenseVoice-Small 常驻服务与本地 LLM 兜底
- 本机推理延迟仍无法接受（例如 P95 > 3 秒）——需人决定是否放弃本地通道
- 无法做到"断网可用"
- 服务需要对外开放端口或常驻后台才能完成验证（超出本地开发范围）

【执行报告格式】
# G0-7 执行报告
## 一、结论（本地通道是否可用、主通道建议）
## 二、部署方案与目录（选 A 还是 C、为什么、仓库外路径、启动命令）
## 三、依赖与环境（独立环境名、包与版本；**CUDA / torch 版本与 `torch.cuda.is_available()` 原文输出**；主环境未被污染的证明）
## 四、服务接口验证（请求 / 响应样例）
## 五、实测指标（首字延迟 / 整段耗时 / 准确率 / **GPU 显存** / CPU 内存 / P50 / P95）
## 六、断网可用性验证（方法与证据、网络已恢复说明）
## 七、热词与上下文参数结论（对本地通道是否有效）
## 八、双通道裁决表与主通道建议
## 九、建议的 asr_local_base_url（含端口确认输出）
## 十、遗留问题与需人确认事项
## 十一、git status 原始输出（证明仓库只新增报告）
````

---

## 附录 A：Gate 0 出口总验收清单

**七份报告**齐备后，逐条核对下表。**全绿才可派发 P1 Wave 1 的任务卡**
（见 `doc/多Agent执行计划.md` 第三章）。

| # | 出口条件 | 依据 | 证据来源 |
|---|---|---|---|
| 1 | D29-D40 已写入 ADR **v1.7** 的 §1 与 §14 | — | ✅ 已完成，核对 ADR 即可 |
| 2 | `pom.xml` 的 `mybatis-plus.version` = 3.5.17，无 `TODO(版本核对)` 残留 | G0-1 | G0-1 报告 §二 |
| 3 | `mvn compile` 与 `mvn package -DskipTests` 退出码 0 | G0-1 | G0-1 报告 §三 |
| 4 | Java 8080 可启动，`GET /health` 返回 `{code,message,data}` 且 `data.status="UP"` | G0-1 | G0-1 报告 §三 |
| 5 | ~~MySQL 真实导入 17 张表无报错，字符集 utf8mb4~~ **✅ 已于 2026-10-01 在本机 MySQL 8.0.46 实测通过**（17 表 / 28 外键 / 8 JSON 列 / 6 行 skills）；G0-2 只需**复验**并产出 `verify-db.ps1` | G0-2 | G0-2 报告 §二 + `scripts/import-db.ps1` |
| 6 | 外键全 `fk_` 前缀、索引全 `idx_`/`uk_` 前缀、无驼峰列名、无三个旧表名 | G0-2 | G0-2 报告 §二 |
| 7 | `skills` 表 8 行，`phase`/`is_active` 与《P1落地设计》§4.8 冻结表逐项一致 | G0-2 | G0-2 报告 §四 |
| 8 | `scripts/verify-db.ps1` 可独立运行 | G0-2 | G0-2 报告 §二 |
| 9 | 演示 Agent 与演示用户已插入，`workspace_path` 指向真实目录 | G0-2 | G0-2 报告 §六 |
| 10 | `contracts/openapi/python-voice.yaml` 已创建，鉴权为 JWT，无 `X-Internal-Key` | G0-3 | G0-3 报告 §二 |
| 11 | `AgentStartRequest` 含 `user_id` / `agent_config` / `api_key`，`agent_config` 与 `agent_configs` 表逐字段对应 | G0-3 | G0-3 报告 §三 |
| 12 | `events.md` §5.6 的「存疑说明」已删除，`tts_request` 有正式字段表；第 1-3、6-7 节无改动 | G0-3 | G0-3 报告 §四 + git diff |
| 13 | P1 链路 5 个接口的 `# TODO 待确认` 已清零；其余 TODO 均标注计划清除阶段 | G0-3 | G0-3 报告 §五、§六 |
| 14 | 三份 yaml 的 OpenAPI lint 结果为 0 error | G0-3 | G0-3 报告 §七 |
| 15 | 代码文件中检索 `scaffold_spec` 返回 0 匹配，且 8 个文件的改动全在注释内 | G0-4 | G0-4 报告 §二、§三 |
| 16 | `pytest` 保持 39 passed | G0-4 / G0-6 | 两份报告 |
| 17 | 分层治理 6 项落地情况已逐条核对 | G0-4 | G0-4 报告 §五 |
| 18 | **LLM 两条链路（flash / max）实测可用**，思考模式关闭参数已确认 | G0-5 | G0-5 报告 §四 |
| 19 | **`enable_search` 可用性有明确结论**（不可用则 D36/D37 需重新裁决） | G0-5 | G0-5 报告 §五 |
| 20 | **ASR 至少一个型号+地址组合可用，且手动模式（`commit()`）验证通过** | G0-5 | G0-5 报告 §六 |
| 21 | **TTS 至少一个 model+voice 配对可用，音频实际可播放** | G0-5 | G0-5 报告 §七 |
| 22 | ADR 记录值与实测值的差异已列明，回填建议已给出（**待人确认后由 AG-ARCH 执行**） | G0-5 | G0-5 报告 §三、§九 |
| 23 | `environment.yml` 已移除 `langchain-sandbox` 与 `playwright`，关键依赖全部锁版本 | G0-6 | G0-6 报告 §二、§三 |
| 24 | `conda env create` 从零成功两次，导入自检 all ok | G0-6 | G0-6 报告 §四、§五 |
| 25 | `G0-6-环境锁定.txt` 已存档（四人环境可复现基线） | G0-6 | 文件存在 |
| 26 | 全程无密钥入库：`git status` 干净，报告中密钥已脱敏 | G0-5 / 全部 | 各报告的 git status |
| 27 | **本地语音通道（SenseVoice-Small 独立服务）可一键启动并返回正确文本** | G0-7 | G0-7 报告 §四 |
| 28 | **断网后本地通道仍可识别**（附证据，且网络已恢复） | G0-7 | G0-7 报告 §六 |
| 29 | `conda list -n verbot` 中 **无** `torch` / `funasr`（D40 核心约束：主环境与语音模型解耦） | G0-6 / G0-7 | G0-7 报告 §三 |
| 30 | **【双通道裁决表】已填齐**（云端列来自 G0-5、本地列来自 G0-7），主通道建议已给出 | G0-5 / G0-7 | 两份报告 |

## 附录 B：任务间的所有权与冲突检查

派发前确认下表，**同一行内的两个任务不得同时跑**：

| 冲突点 | 涉及任务 | 处理 |
|---|---|---|
| `HealthController.java` 的 Javadoc | G0-1 与 G0-4 | 二者都会改这一行注释。**串行执行**，或指定由 G0-1 改、G0-4 只核对 |
| `contracts/**` | G0-3 独占 | G0-4 明确禁止改 `contracts/**`，无冲突 |
| `database/seed.sql` | G0-2 独占 | G0-5/G0-6 均不涉及，无冲突 |
| `ai-python/environment.yml` | G0-6 独占 | G0-5 明确要求装在【临时虚拟环境】，不动项目环境，无冲突 |
| `ai-python/app/**` 注释 | G0-4 独占 | G0-5/G0-6 明确禁止改 app/ 下文件，无冲突 |
| `ai-python/app/tools/registry.py` | **G0-2 不得改** | G0-2 只改 `seed.sql` 并在报告中列出 registry 待改项，实际修改由 P1 的 T1（AG-PY-TOOL）执行 |
| `ai-python/.env.example` | 本批任务均不改 | 4 个新变量占位由 P1 Wave 1 的 T5 负责，避免与 G0-2 撞车 |
| **本地 ASR 服务的部署目录（仓库外）** | **G0-7 独占** | G0-6 只改仓库内的 `environment.yml`；G0-7 只在仓库外建独立环境（如 `conda create -n verbot-asr`），两者**不冲突**。但 **G0-7 收尾必须验证 `verbot` 主环境里没有 torch/funasr**（D40），这一验收项要等 G0-6 完成后才有意义 |
| `ai-python/app/core/config.py` | 本批任务均不改 | `asr_provider` / `asr_local_base_url` 两个新字段由 P1 Wave 1 的 **T0** 统一加入；G0-5 与 G0-7 都只在报告里给建议值 |
| 本机 MySQL（3306） | **G0-2 独占** | G0-7 不涉及数据库；G0-2 是**唯一**允许连本机库做写入的任务（且只写 `verbot` 库） |

**推荐派发组合**：
- 第一批（可同时）：G0-1、G0-5、G0-6、**G0-7**
  （G0-6 需等 G0-5 的 dashscope 版本结论，可先做增删后锁版本；
   G0-7 只写仓库外的独立目录，可与 G0-6 并行，
   但其「主环境干净」验收项需在 G0-6 完成后复验；
  G0-7 的权重已预下载、micromamba 路径已知，可直接开工，只需用 CUDA 版 torch）
- 第二批（可同时）：G0-2、G0-3、G0-4（G0-4 需等 G0-1 完成以避免 HealthController 冲突）

## 附录 C：执行时序建议

【已完成，不计入工期】本机 MySQL 8.0.46 已导入 17 表（`scripts/import-db.ps1`，幂等可复跑）；
Redis Stack 已由 Docker 拉起（`verbot-redis`，healthy，6379 + 8001）；
D40 与 §15 第 23-24 条已写入 ADR v1.7。

```
Day 1  ┌─ G0-5 百炼模型验证（最高风险，最先启动，需要人提供密钥与 WorkspaceId）
       ├─ G0-1 Java 版本修复与首次编译（独立，可并行）
       ├─ G0-6 依赖增删 + 首次 conda env create（独立，可并行；含移除 faster-whisper）
       └─ G0-7 本地语音通道部署（可并行：仓库外独立环境，不碰仓库；
                权重已预下载、micromamba 路径已知，可直接开工；须用 CUDA 版 torch）

Day 2  ┌─ G0-5 续（ASR/TTS 逐个型号试，最耗时）
       ├─ G0-2 数据库复验 + verify-db.ps1 + 工具清单冻结（本机 MySQL 已就绪，无需起容器）
       ├─ G0-6 版本锁定 + 二次创建验证（依赖 G0-5 的 dashscope 版本结论）
       ├─ G0-7 续（实测指标 + 断网测试 + 主环境干净复验）
       └─ G0-4 注释清理（依赖 G0-1 完成，避免 HealthController 冲突）

Day 3  ┌─ G0-3 契约补齐（依赖 G0-5 的 enable_search 结论、G0-2 的 agent_configs 确认）
       └─ G0-5 / G0-7 报告定稿 → 合并出一张【双通道裁决表】提交给人确认

Day 4  ┌─ 人确认双通道裁决 → AG-ARCH 修订 ADR（D18/D19 型号回填、asr_provider 默认值）
       └─ G0-3 收尾 + OpenAPI lint

Day 5  └─ Gate 0 出口评审：逐条核对附录 A 的 30 项，全绿则派发 P1 Wave 1
```

**关键路径**：`G0-5（云端模型验证）+ G0-7（本地通道）→ 双通道裁决 → G0-3（契约补齐）
→ Gate 0 出口 → T2（ASR/TTS 实现）`。
G0-5 若发现 ADR 记录的型号不可用，会连带影响 D10/D18/D19 与 T2/T3/T6 的实现细节；
G0-7 若发现本地通道不可用（如 CPU 推理 P95 > 3 秒），则会改变 D40 的主通道建议。
**这两个是全项目唯一可能推翻语音选型的节点，所以必须最先做**——
这一点 P0待办清单第 92 行早就提示过了。

---

*Verbot 项目组 · 2026-10-01 · 本文档为 L2，随 Gate 0 执行结果更新*
