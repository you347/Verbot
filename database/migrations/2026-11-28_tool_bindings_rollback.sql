-- ============================================================================
-- R-13 · 回滚：Office/DayMind 工具绑定
-- ============================================================================
-- 日期   ：2026-11-28
-- 对应   ：database/migrations/2026-11-28_tool_bindings.sql
-- 范围（严格反向，且不破坏用户数据）：
--   1) 删除本迁移为 demo/默认 Agent 补的 10 条绑定（与迁移的 WHERE 口径一致）；
--   2) 删除 10 个 skills 中**已无任何 Agent 引用**的行（Office 3 + DayMind 7）。
--      有引用的行保留：可能是用户在迁移后自行绑定的技能，删除会经
--      fk_agent_skills_skill_id（ON DELETE CASCADE）级联丢失用户绑定。
-- 说明：
--   - DayMind 7 条若在本迁移之前已由 database/seed-daymind-skills.sql 建立，
--     且回滚时仍被其它 Agent 引用，则保留（不越权撤销更早脚本的成果）；
--     若已无引用而被删除，重新执行 seed-daymind-skills.sql 即可恢复。
--   - 不删除/不修改任何其它 skills、agent_skills 行。
-- 幂等：两条语句均可重复执行（第二次执行影响 0 行）。
-- 执行纪律：本脚本**未**在共享 MySQL 3307 上执行；由主控按需执行，执行前备份。
-- ============================================================================

SET NAMES utf8mb4;

-- 1) 移除 demo/默认 Agent 上由本迁移补的绑定（用户为其它 Agent 的绑定不动）
DELETE ak
FROM agent_skills ak
JOIN agent_configs a ON a.id = ak.agent_id
JOIN skills s ON s.id = ak.skill_id
WHERE a.is_deleted = 0
  AND (
    a.user_id = (SELECT id FROM users WHERE username = 'demo')
    OR (
      a.name = '百炼助手'
      AND NOT EXISTS (SELECT 1 FROM users WHERE username = 'demo')
    )
  )
  AND s.skill_code IN (
    'office_docx_write', 'office_xlsx_write', 'office_read',
    'daymind_query_schedule', 'daymind_create_task', 'daymind_update_task',
    'daymind_delete_task', 'daymind_create_habit', 'daymind_check_habit',
    'daymind_due_reminders'
  );

-- 2) 仅删除已无任何 Agent 引用的技能行（保护用户绑定不被级联删除）
DELETE s
FROM skills s
LEFT JOIN agent_skills ak ON ak.skill_id = s.id
WHERE s.skill_code IN (
    'office_docx_write', 'office_xlsx_write', 'office_read',
    'daymind_query_schedule', 'daymind_create_task', 'daymind_update_task',
    'daymind_delete_task', 'daymind_create_habit', 'daymind_check_habit',
    'daymind_due_reminders'
  )
  AND ak.skill_id IS NULL;