-- P6/A1：工具结果账本 tool_result_events（只追加，不修改）
--   C1 的折叠只作用于「喂给模型的那一份」，折叠后的中段是不可逆丢弃；CLC 负债闭环要求
--   「压缩即负债、负债可偿还」，偿还的前提是原文另有归属。此前 task_steps.output_result
--   只存 result.message（摘要），正文从未入账，且该字段被前端 ToolCallCard 直接渲染、
--   同时承担「成功结果」与「失败原因」两种语义，不能改造成正文容器。故新增独立账本表。
--
--   唯一键为什么是 (task_id, run_id, step_order, tool_call_id)：step_order 由
--   _call_llm_for_reply 内的局部计数产生（orchestrator.py:2443 `step_order = 0`），
--   续跑同一 run_id 时会从 1 重新计数；同一轮 LLM 还可并行发多个 tool_calls。
--   少了 tool_call_id，续跑后的正文会被当成重复而静默丢行——账本最不能接受静默丢。
--   run_id / tool_call_id 均 NOT NULL（缺省用空串）：MySQL 唯一索引对 NULL 不判重，
--   留 NULL 会让结构性判重整条失效。
--
--   content 用 MEDIUMTEXT：入账上限按字符计（Java 侧再校验一次），utf8mb4 最坏 4 字节/字符
--   会越过 TEXT 的 64KB。不建物理外键、不建 updated_at（与 P5 各表一致，且避免误导「可改」）。
--   写权归属 Java：Python 经 POST /api/v1/callback/tasks/{task_id}/tool-results 上报。

CREATE TABLE IF NOT EXISTS tool_result_events (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id           BIGINT UNSIGNED NOT NULL COMMENT '所属任务',
  run_id            CHAR(36)        NOT NULL DEFAULT '' COMMENT '运行ID（task_runs.run_id）；无 run/超长时为空串，不用 NULL（唯一键需全非空）',
  step_order        INT             NOT NULL COMMENT '步骤序号（与 task_steps 同口径，每次 run 从 1 起）',
  tool              VARCHAR(64)     NOT NULL COMMENT '工具编码（file_read/web_scrape/shell_exec...）',
  tool_call_id      VARCHAR(64)     NOT NULL COMMENT 'LLM tool_calls 调用ID：与 step_order 共同定位一次工具执行',
  status            VARCHAR(16)     NOT NULL COMMENT 'done/error（软性失败也入账，正文即失败说明）',
  message           VARCHAR(512)    DEFAULT NULL COMMENT '结果摘要（ToolResult.message 原文，与正文分列不混用）',
  content           MEDIUMTEXT      DEFAULT NULL COMMENT '折叠前的完整工具结果文本；超入账上限时存前 N 字符并置 ledger_truncated=1',
  char_count        INT UNSIGNED    NOT NULL DEFAULT 0 COMMENT '原文总字符数（截断前，模型侧看到的折叠长度不在本表）',
  ledger_truncated  TINYINT(1)      NOT NULL DEFAULT 0 COMMENT '1=本行 content 被入账上限截断过（原文比 content 更长）',
  source_truncated  TINYINT(1)      NOT NULL DEFAULT 0 COMMENT '1=工具侧先行截断（ToolResult.truncated，如 file_read_max_chars）',
  sha256            CHAR(64)        DEFAULT NULL COMMENT '本行 content 的 sha256（服务端计算，不采信客户端值）；截断行即为原文前缀的摘要',
  duration_ms       INT             DEFAULT NULL COMMENT '工具执行耗时（毫秒）',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_tool_result_events_call (task_id, run_id, step_order, tool_call_id),
  KEY idx_tool_result_events_created (created_at),
  KEY idx_tool_result_events_run (run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='工具结果账本（只追加，不修改；P6/A1）';
