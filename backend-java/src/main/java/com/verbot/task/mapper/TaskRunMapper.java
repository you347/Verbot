package com.verbot.task.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.task.entity.TaskRun;

/**
 * 任务运行实例数据访问，表 {@code task_runs}（P5/V2）。
 *
 * <p>说明：由 {@code VerbotApplication} 上的 {@code @MapperScan("com.verbot.**.mapper")}
 * 统一扫描注册。查询由 Service 层按 {@code task_id} / {@code state} 过滤。</p>
 */
public interface TaskRunMapper extends BaseMapper<TaskRun> {
}
