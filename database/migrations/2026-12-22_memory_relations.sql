-- ============================================================================
-- LA-13（可选图谱）· memory_relations 轻量实体关系表
-- ============================================================================
-- 日期   ：2026-12-22
-- 依据   ：docs/06-learning-adaptation-design.md §6.4 / §19.6 LA-3（LA-13）
-- 范围（只增不改，additive）：
--   新表 memory_relations：Reflect 可选产出的实体关系（subject, relation, object），
--   仅用于召回时 1 跳扩展作为 RRF 第 3 路（w_rel=0.5），不建图数据库、不做多跳推理。
-- 约束：
--   - source_memory_type ∈ agent_memory/global_memory，source_memory_id 为该来源记忆 ID；
--   - confidence ∈ [0,1]（DECIMAL(4,3) 存 3 位小数）；
--   - 写权：仅 Java 写/读（Python 经内部回调写入与 expand 查询，不直连本表）；
--   - 不建物理外键（与 memory_feedback / skill_drafts 同风格，归属由 Java 校验）；
--   - 唯一键保证同用户同 Agent 同三元组同来源幂等；
--   - 本脚本只能执行一次（重复执行报 1050，属预期保护）；
--   - 回滚：见同目录 2026-12-22_memory_relations_rollback.sql。
-- ============================================================================

CREATE TABLE IF NOT EXISTS memory_relations (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id            BIGINT UNSIGNED NOT NULL,
  agent_id           BIGINT UNSIGNED NOT NULL,
  subject            VARCHAR(120)    NOT NULL COMMENT '主语实体',
  relation           VARCHAR(60)     NOT NULL COMMENT '关系词',
  object             VARCHAR(120)    NOT NULL COMMENT '宾语实体',
  source_memory_type VARCHAR(20)     NOT NULL COMMENT 'agent_memory/global_memory',
  source_memory_id   BIGINT UNSIGNED NOT NULL COMMENT '来源记忆 ID（agent_memories.id 或 global_memories.id）',
  confidence         DECIMAL(4,3)    NOT NULL DEFAULT 0.500 COMMENT '关系置信度 [0,1]',
  created_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at         DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_relations_source_triple
    (user_id, agent_id, source_memory_type, source_memory_id, subject, relation, object),
  KEY idx_memory_relations_user_agent_source (user_id, agent_id, source_memory_type, source_memory_id),
  KEY idx_memory_relations_user_agent_subject (user_id, agent_id, subject),
  KEY idx_memory_relations_user_agent_object (user_id, agent_id, object)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='记忆实体关系表（LA-13 可选图谱；1 跳召回第 3 路，Java 唯一读写）';
