-- 2026-12-14 users.phone 改为可选
-- 注册与找回密码不再强制绑定手机号，支持仅使用邮箱 + 邮箱验证码完成注册/找回。
ALTER TABLE users
  MODIFY COLUMN phone VARCHAR(20) DEFAULT NULL COMMENT '手机号（可选绑定，注册未填或邮箱注册时为 NULL；登录/找回密码凭证）。默认中国大陆 11 位；含国际区号时存 E.164 形态如 +8613800138000';
