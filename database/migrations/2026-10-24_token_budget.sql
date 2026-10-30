-- ============================================================================
-- 2026-10-24 预算护栏：任务级 token 预算 + 用户默认预算
-- 说明：NULL 表示不限制；达到 80% 提示，达到 100% 停止执行并置 waiting_input。
-- ============================================================================

ALTER TABLE tasks
  ADD COLUMN token_budget INT DEFAULT NULL
    COMMENT '任务 token 预算（NULL=不限制；达 80% 提示，达 100% 停止）' AFTER plan_steps;

ALTER TABLE user_settings
  ADD COLUMN default_token_budget INT DEFAULT NULL
    COMMENT '新建任务的默认 token 预算（NULL=不限制）' AFTER language;
