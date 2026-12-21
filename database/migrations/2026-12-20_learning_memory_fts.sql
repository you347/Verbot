-- ============================================================================
-- LA-2 / LA-07 · 混合检索：MySQL 8 FULLTEXT ngram 索引（agent_memories / global_memories）
-- ============================================================================
-- 日期   ：2026-12-20
-- 依据   ：docs/06-learning-adaptation-design.md §6.4 / §19.6 LA-2
-- 范围（只增不改，additive）：
--   1) agent_memories.content 增 FULLTEXT 索引 ft_agent_memories_content（ngram 解析器）；
--   2) global_memories.content 增 FULLTEXT 索引 ft_global_memories_content（ngram 解析器）。
-- 说明：
--   - 使用 MySQL 8 内置 ngram parser 支持中文专有名词/路径/编码词面召回；
--   - 不新建 SQLite 侧索引（D-LA-03）：索引随业务行天然同步，零同步箱/零漂移；
--   - 本脚本只能执行一次（重复执行报 1061 Duplicate key name，属预期保护）；
--   - 回滚：见同目录 2026-12-20_learning_memory_fts_rollback.sql。
-- ============================================================================

ALTER TABLE agent_memories
  ADD FULLTEXT KEY ft_agent_memories_content (content) WITH PARSER ngram;

ALTER TABLE global_memories
  ADD FULLTEXT KEY ft_global_memories_content (content) WITH PARSER ngram;
