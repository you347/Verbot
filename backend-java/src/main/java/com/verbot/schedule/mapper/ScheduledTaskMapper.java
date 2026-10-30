package com.verbot.schedule.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.schedule.entity.ScheduledTask;

import org.apache.ibatis.annotations.Mapper;

/** 定时任务数据访问，表 {@code scheduled_tasks}。 */
@Mapper
public interface ScheduledTaskMapper extends BaseMapper<ScheduledTask> {
}
