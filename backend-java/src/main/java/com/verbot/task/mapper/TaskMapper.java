package com.verbot.task.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.task.entity.Task;

/**
 * 任务数据访问，表 {@code tasks}。查询一律由 Service 层以 {@code user_id} 过滤。
 */
public interface TaskMapper extends BaseMapper<Task> {
}