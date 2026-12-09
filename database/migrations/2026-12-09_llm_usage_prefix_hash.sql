ALTER TABLE llm_usage
  ADD COLUMN prefix_hash CHAR(64) DEFAULT NULL
  COMMENT '请求稳定前缀 SHA-256（P0.3 A/B；NULL=未采集，不得伪造）'
  AFTER run_id;
