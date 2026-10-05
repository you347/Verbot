package com.verbot.task.service;

import org.springframework.stereotype.Service;

/**
 * 任务模块服务（空骨架）。
 *
 * <p>用途：承载任务 CRUD 与执行编排，对应表 {@code tasks} / {@code task_steps} /
 * {@code task_snapshots}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第七节（tag: task）；
 * {@code contracts/openapi/python-internal.yaml}（Java -> Python 下发）；
 * {@code database/schema.sql} tasks 表（status: created/planning/executing/waiting_input/
 * done/error/retrying/cancelled）。</p>
 *
 * <p>TODO(P1)：实现列表/新建/详情/确认计划/重试；执行、停止、输入回复经内部接口下发 Python。
 * 本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class TaskService {
}