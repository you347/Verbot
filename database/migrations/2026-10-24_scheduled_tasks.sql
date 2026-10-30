-- ============================================================================
-- 2026-10-24 定时任务（简报 + 定时 = 值班交接）
-- 语义：保存一个任务模板与调度规则；Java 每分钟扫描到点的记录，建任务并下发。
-- ============================================================================

CREATE TABLE IF NOT EXISTS scheduled_tasks (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '定时任务ID，主键',
  user_id           BIGINT UNSIGNED NOT NULL COMMENT '所属用户ID，外键→users.id',
  name              VARCHAR(100)    NOT NULL COMMENT '名称（如"每日产出汇总"）',
  agent_id          BIGINT UNSIGNED NOT NULL COMMENT '执行 Agent ID，外键→agent_configs.id',
  input_text        TEXT            NOT NULL COMMENT '任务提示词（原样作为新任务的 input_text）',
  command_mode      VARCHAR(10)     NOT NULL DEFAULT 'goal' COMMENT '命令模式：plan/goal',
  workspace_path    VARCHAR(500)    NOT NULL COMMENT '任务工作区',
  token_budget      INT             DEFAULT NULL COMMENT '单次运行的 token 预算（NULL=不限制）',
  schedule_kind     VARCHAR(20)     NOT NULL DEFAULT 'daily' COMMENT '调度类型：daily/weekly/interval',
  schedule_hour     TINYINT         DEFAULT NULL COMMENT 'daily/weekly：小时 0-23',
  schedule_minute   TINYINT         NOT NULL DEFAULT 0 COMMENT 'daily/weekly：分钟 0-59',
  schedule_weekday  TINYINT         DEFAULT NULL COMMENT 'weekly：星期 1-7（1=周一）',
  interval_minutes  INT             DEFAULT NULL COMMENT 'interval：间隔分钟数（>=5）',
  enabled           TINYINT         NOT NULL DEFAULT 1 COMMENT '是否启用：0=暂停 1=启用',
  next_run_at       DATETIME        NOT NULL COMMENT '下次运行时间（调度器按此扫描）',
  last_run_at       DATETIME        DEFAULT NULL COMMENT '上次运行时间',
  last_task_id      BIGINT UNSIGNED DEFAULT NULL COMMENT '上次生成的任务ID',
  run_count         INT             NOT NULL DEFAULT 0 COMMENT '累计运行次数',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_sched_due (enabled, next_run_at),
  KEY idx_sched_user (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='定时任务表';
