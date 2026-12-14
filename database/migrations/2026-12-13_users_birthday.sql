-- 2026-12-13 users.birthday
-- 注册时可选填写生日；填写时必须早于今天且年龄大于 8 岁（应用层校验）。
ALTER TABLE users
  ADD COLUMN birthday DATE DEFAULT NULL COMMENT '生日（可选；填写时必须早于今天且年龄大于 8 岁）' AFTER avatar_url;
