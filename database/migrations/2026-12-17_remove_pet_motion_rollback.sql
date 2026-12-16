-- 回滚：动作已按用户裁决永久下线，不恢复 pet_motion。
-- 如需恢复，请先确认换用带手臂骨骼参数的模型，再手工重新插入 pet_motion 与绑定。
SELECT 'pet_motion 已按用户裁决下线，无自动回滚' AS notice;
