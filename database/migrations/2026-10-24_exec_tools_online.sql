-- ============================================================================
-- 2026-10-24 exec 工具通电（存量库增量；seed.sql 已同步同一口径）
--
-- 背景：code_exec / shell_exec 的护栏（沙箱门禁 + 单步操作许可）早已实现，
--       但下面两处任一不满足，Agent 在运行时都拿不到这两个工具：
--         ① skills.is_active = 0
--         ② 演示 Agent 未绑定这两条技能
--            （_select_enabled_skill_specs = agent_skills 绑定 ∩ registry 已启用）
--       这就是「护栏装好了没通电」。
--
-- 本迁移只负责让工具「能被 Agent 看见」，不改变任何安全语义。是否真的执行仍由两道防线决定：
--         1) ai-python 的 SANDBOX_ENABLED=false 时 sandbox_guard 直接拒绝（「P2 阶段开放」）；
--         2) =true 时每次调用都要过「单步操作许可」面板，超时按拒绝处理
--            （contracts/ws/events.md §5.10）。
--
-- 幂等：UPDATE 可重复执行；INSERT IGNORE 依赖 uk_agent_skills_agent_id_skill_id。
-- ============================================================================

USE verbot;

-- 1) 两条高危技能置为「已登记且对外可见」
UPDATE skills SET is_active = 1 WHERE skill_code IN ('code_exec', 'shell_exec');

-- 2) 给演示 Agent 绑定这两条技能
INSERT IGNORE INTO agent_skills (agent_id, skill_id)
SELECT a.id, s.id
FROM agent_configs a
JOIN skills s ON s.skill_code IN ('code_exec', 'shell_exec')
WHERE a.user_id = (SELECT id FROM users WHERE username = 'demo');

-- 3) 其他用户自建的 Agent 默认【不】自动通电：绑定 exec 等于允许它在你的机器上执行命令，
--    应由用户自己在「智能体管理」里显式勾选。确需批量放开时手工执行下面这段（把 ? 换成用户 id）：
-- INSERT IGNORE INTO agent_skills (agent_id, skill_id)
-- SELECT a.id, s.id FROM agent_configs a
-- JOIN skills s ON s.skill_code IN ('code_exec', 'shell_exec')
-- WHERE a.user_id = ?;

-- 校验（预期：8 行 is_active=1；演示 Agent 绑定数为 8）
-- SELECT skill_code, is_active FROM skills ORDER BY skill_code;
-- SELECT COUNT(*) FROM agent_skills WHERE agent_id = (
--   SELECT id FROM agent_configs WHERE name = '百炼助手'
--     AND user_id = (SELECT id FROM users WHERE username = 'demo'));