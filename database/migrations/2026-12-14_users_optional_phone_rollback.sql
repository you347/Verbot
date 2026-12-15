-- 2026-12-14 users.phone 改为可选（回滚）
-- 注意：若存在 phone IS NULL 的数据，需先补齐手机号后再执行本回滚。
ALTER TABLE users
  MODIFY COLUMN phone VARCHAR(20) NOT NULL COMMENT '手机号（注册必填，登录/找回密码凭证）。默认中国大陆 11 位；含国际区号时存 E.164 形态如 +8613800138000';
