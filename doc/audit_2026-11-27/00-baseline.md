# 审计基线备忘（0号总控 · 2026-11-27）

> 本文由 0号总控审计官生成，作为 A1~A6 六路子 Agent 的共同上下文。
> 纪律：本次审计**只读、不改任何项目代码**；子 Agent 只允许写自己的报告文件与本目录下的草稿。
> 所有结论必须带证据（文件:行号 / 命令复现 / URL），无证据的断言一律打回。

## 一、被审对象

| 项 | 值 |
|---|---|
| 项目名称 | Verbot（沃博特） |
| 项目路径 | `C:\Users\Lenovo\Desktop\Verbot` |
| 项目形态 | 多 Agent 编排 + 工具调用的桌面 AI 助手（语音交互、任务拆解、多 Agent 执行、产出落盘、桌宠浮窗） |
| 技术栈 | Vue 3 + Vite + Pinia（:5175） / Java 21 + Spring Boot 4.0.8 + MyBatis-Plus + Sa-Token（:8082） / Python 3.13+FastAPI+LangGraph（:8000） / MySQL 8（:3307）+ Redis（:6380）+ ChromaDB / Tauri 2 桌面壳（Rust） |
| 当前阶段 | README 自称 P4（桌面悬浮助手收口），AG 支线已推进到 V2 Phase B；`ai-python/app/main.py:47` 的 `PROJECT_PHASE` 仍写 "P0" |
| Git 状态 | master `79575f4`，ahead origin/master **42** 个提交（未 push）；仓库存在 30+ 个历史 worktree（`C:\Users\Lenovo\Desktop\Verbot-worktrees\*`），审计一律以主工作树为准，禁止进入/改动 worktree |
| 运行态 | 审计开始时本机 8000 / 8082 / 5175 / 3307 / 6380 均已在监听；`ai-python/.env` 存在（内容不得写入任何报告） |

## 二、模块清单（文件 + 一句话职责）

### Python AI 服务 `ai-python/app/`（约 43k 行，93 个测试文件）

| 路径 | 职责 |
|---|---|
| `app/main.py` | FastAPI 应用工厂、CORS、统一异常、WS 凭据日志脱敏、Effect 队列启动重放 |
| `app/core/orchestrator.py`（7296 行） | Agent 总控：LangGraph 任务图（fetch_agent_config → classify_intent → plan → await_confirmation → execute → persist → notify）、ReAct 工具循环、clarify 续跑、多 Agent supervisor、权限决议、心跳、Effect 处理 |
| `app/core/state.py` | Agent 实时状态写 Redis + WS 推送 |
| `app/core/intent.py` / `clarify.py` / `clarify_evaluator.py` | 意图分类（7 标签 + tool calling）、澄清卡与评估器 |
| `app/core/llm.py` | LLM 客户端工厂（chat/reasoning/vision 三档，百炼 OpenAI 兼容，本地 llama.cpp 兜底开关） |
| `app/core/config.py` | pydantic-settings 集中配置（全部环境变量注入，SecretStr） |
| `app/core/prompts/agent_define.py`（246 行）/ `intent.py`（116 行） | 系统提示词与意图提示词定义 |
| `app/core/memory.py`（1656 行） | 四象限记忆（长期/短期/共享/画像）、向量检索、记忆抽取 |
| `app/core/steer.py` / `effects.py` / `verify*.py` | 中途干预、Effect 队列（幂等回调）、写后校验探针 |
| `app/core/comm/*` | Agent 间消息 hub/guard/rule_engine |
| `app/tools/registry.py`（519 行） | 执行层工具注册表（文件/Office/搜索/Kwey/DayMind/代码与 Shell 执行等 ~23 个工具规格） |
| `app/tools/{file,office,web,exec,system,daymind,kwey,delegate}_tools.py` | 各工具实现（file_write/read、docx/xlsx、web_search/fetch、code_exec/shell_exec、日程习惯、Kwey 知识库、子智能体委派） |
| `app/safety/{permission_policy,sandbox_guard,net_guard,rate_limit}.py` | 权限策略（mode/allow/ask/deny/受保护路径）、沙箱门禁、SSRF 防护、限流 |
| `app/routers/{internal,voice,ws,agent_draft}.py` | Java→Python 内部接口 / ASR-TTS / 唯一 WS / Agent 草稿 |
| `app/services/{asr,tts,wake,vad,team_run,team_plan,decompose,vector_store,embedding,java_callback,semantic_events}.py` | 语音链路、唤醒、团队编排、任务拆解、向量、Java 回调、语义事件 |
| `app/mcp/*` | MCP 客户端（stdio/http 传输、协议、运行时） |
| `app/workspace/*` | 工作区边界、write_scope、snapshots/diffing、worktrees、manifest |
| `ai-python/tests/`（93 个 test_*.py） | pytest 单测/验收/回归（含真 MCP fake server、权限策略、记忆、编排） |
| `ai-python/evals/` | 真实评测驱动（clarify_driver/delivery_driver/team_driver/run_live、seed_cases.json 等） |
| `ai-python/sandbox/` | Docker 沙箱执行器（code_exec/shell_exec） |

### Java 后端 `backend-java/`（415 个 .java，99 个测试类）
业务包（`src/main/java/com/verbot/`）：agent、agentrun、apikey、auth、callback、common、conversation、event、file、internal、memory、message、notification、output、report、schedule、search、session、skill、task、team、usage、user、workspace。
职责：用户/任务/会话/记忆/产出/团队/定时/事件日志/用量等稳态数据与 REST；不做 AI 判断；内部回调有 `X-Internal-Key`、幂等与归属校验。

### 前端 `frontend/`（Vue 3 + TS）
16 个视图（Dashboard/Agents/Tasks 详情/Messages/Outputs/Reports/Usage/Schedules/Skills/Memory/Search/Profile/Help/Voice/Login/PetWindow）+ workbench、pet、shell、pages 组件群；WS 直连 Python :8000；生产构建 `vue-tsc --noEmit && vite build`；vitest 测试底座（PET-18 起）。

### 桌面壳 `desktop/`
Tauri 2（Rust，`src-tauri/`）：透明置顶桌宠浮窗、点击穿透、托盘、Alt+Space；`tauri.conf.json` 当前 `csp: null`、`windows: []`（窗口由 Rust 侧动态创建）。

### 其他
- `contracts/`：openapi（java-api/python-internal/python-voice）、ws/events.md、mqtt；L1 契约唯一真源。
- `database/`：schema.sql（35 个 CREATE TABLE，README 说 17 张，已漂移）+ migrations（截至 2026-11-26 tool_permission_requests）。
- `doc/`：L1 = 架构决策记录/文档索引与效力等级/多Agent执行计划/安全沙箱设计；L2 = 电子规划 p1-p4、se、ag 任务卡与报告。
- `scripts/`：dev.ps1（Docker 栈）、stack.ps1、verify-*.ps1、wake-daemon.ps1 等。
- `demo-workspace/`：演示产出（部分未跟踪）；`prototype/`（静态原型）、`hardware-esp32/`（P5 占位，不部署）、`desktopPet-master/`（第三方宠物素材参考）、`ds-superAgent/`（外部 harness 拆解文档）、`VerbotPage/`+`chatgpt_ui/`（旧页面/样例，非主链）。

## 三、入口与启动

| 服务 | 入口 | 启动 |
|---|---|---|
| Python | `ai-python/app/main.py`（ASGI `app`） | `conda activate verbot; cd ai-python; uvicorn app.main:app --port 8000` |
| Java | `backend-java` Spring Boot 主类（`com.verbot`） | `cd backend-java; mvn spring-boot:run` |
| 前端 | `frontend/src/main.ts` | `cd frontend; npm run dev` |
| 桌面壳 | `desktop/src-tauri` | `cd desktop; npm run dev`（Tauri dev，依赖 5175） |
| 依赖栈 | `scripts/dev.ps1 start` | Docker MySQL/Redis |

健康检查：Python `GET /health`；Java `GET /health`；Vue 5175；WS 唯一端点 `ws://127.0.0.1:8000/ws/agent_status`。

## 四、配置与密钥

- `ai-python/.env`（存在，含 `DASHSCOPE_API_KEY`、`INTERNAL_API_KEY` 等；**任何报告不得摘录明文**）。
- Java 密钥全部 `${ENV:default}` 注入（`application.yml` 头部安全基线声明）；`.env` 覆盖关系见 `application-dev.yml`。
- `settings` 用 SecretStr；`require_dashscope_key()` 延迟校验，单测无 key 可跑。

## 五、已有审计/调研资产（子 Agent 必须继承，不得假装从零发现）

1. `doc/电子规划/agent-system-audit-2026-11-11.md`：上一轮五维审计，列了 7 条高危缺陷（workspace 零校验、thread_id 只用 session_id、工具结果无 untrusted 隔离、3 个工具 TypeError、WS 事件全丢、记忆无敏感过滤、权限 fail-open）。**本轮必须核实这些条目当前是否已修复/仍存在**（后续 AG V2 系列可能已修复部分）。
2. `doc/电子规划/agent-systems-deep-dive-2026-11-22.md`：WorkBuddy/Trae/Qoder/Codex/DeepSeek Harness 对标报告（外部能力按官方文档标注置信度，未真机试用）。A1 以此为起点做增量验证与补充（包括题目要求的 ZCode/智谱、Manus、Claude Code）。
3. `doc/电子规划/ag/report/V2-E2E-2026-11-24.md`：真 HTTP/真 DOM E2E 记录（WS ticket、重连、Office 预览、workspace 边界），并披露未覆盖路径。
4. `doc/电子规划/se/report/*`、`doc/电子规划/ag/report/*`：各卡执行报告（取证原文）。

## 六、总控观察到的表层现象（仅记录，不下结论）

1. README 自称 P4，`ai-python/app/main.py:47` 仍写 `PROJECT_PHASE = "P0"`；`ai-python/README.md` 目录说明仍停留在 P1 骨架口径（"TODO(P1)"、"骨架方法抛 501"），与现有 43k 行实现明显不一致 → 文档漂移候选。
2. `orchestrator.py` 单文件 7296 行，承担任务图、ReAct、权限、心跳、Effect、多 Agent、事件发射等多职责 → 可维护性候选。
3. master 领先 origin 42 个提交且存在 30+ 个功能 worktree → 交付/分支治理候选。
4. schema.sql 实际 35 个 CREATE TABLE，README/文档仍称 17 张表 → 文档与数据面漂移候选。
5. 上一轮审计的 7 条高危里至少 workspace 根校验、WS ticket/重连已见 V2 修复痕迹（`7cba5c1`、`abedafc`、`cf83a45`）；其余条目状态未知 → 交给 A3/A4 核实。
6. 仓库存在多份"旧页面/参考实现"目录（`chatgpt_ui/`、`VerbotPage/`、`desktopPet-master/`、`ds-superAgent/`），可能造成"看似有功能实则不在主链"的误判 → 各 Agent 判断"存在"时必须确认是否被主链调用。

## 七、子 Agent 共同纪律（违反即打回）

1. **只读代码**：禁止修改/格式化/删除任何项目源码、配置、数据库 schema；禁止 git checkout/reset/stash/commit/push；禁止进入或改动 `Verbot-worktrees`。
2. **服务已在运行**：禁止停止/重启 8000/8082/5175/3307/6380 上的进程；需要动态验证时直接复用现有服务；若服务不可用，记录为"未能实测"而不是重启。
3. **动态测试隔离**：A3/A5/A4 的写操作只允许落在 `C:/Users/Lenovo/Desktop/Verbot/.run/audit-2026-11-27/<你的代号>/` 下（自行创建）；数据库只允许插入带 `audit27-` 前缀的临时数据并在报告里登记，能清理则清理，不能清理必须列出。
4. **密钥纪律**：可确认 `.env` 键是否存在，但**不得在报告/回传中摘录任何密钥值**；截图与日志同样脱敏。
5. **LLM 成本纪律**：动态真任务合计 ≤3 个（A3）/ ≤2 个（A5）/ ≤2 个（A4），其余场景用静态或 HTTP 探针替代；每个未跑的场景必须标明"未实测及原因"。
6. **写文件**：每路只写自己的报告 `doc/audit_2026-11-27/A<N>-report.md`；不得写其他文件。
7. **回传**：最终消息按《回传格式约定》字段 1~8 返回；raw_report 可指向已落盘文件并附 ≤150 行摘要（总控会读文件）。

## 八、统一回传格式（缺一打回）

```text
1. reporter: A1~A6
2. audit_time: 完成时间
3. methods_used: 实际使用的手段（联网搜索需列关键词与信息源；动态测试需列命令）
4. evidence_quality: A/B/C 自评
5. findings: 每条含 id(A<N>-01) / severity(致命/高/中/低) / claim / evidence(文件:行号或复现步骤或URL) / suggestion
6. confidence: 高/中/低 + 不确定处如实说明
7. open_questions: 需总控裁定的问题
8. raw_report: 落盘路径 doc/audit_2026-11-27/A<N>-report.md + 摘要
```

## 九、评分口径（总控终审用，子 Agent 可参照）

- 0-2 不可用 / 3-4 能跑但随时翻车 / 5-6 勉强及格 / 7-8 良好生产可用 / 9-10 优秀。
- 每个分数必须附 ≥2 条具体证据。