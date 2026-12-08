package com.verbot.task.service;

import com.verbot.task.dto.response.TaskChangeSetData;
import com.verbot.task.dto.response.TaskChangesSummaryData;

/**
 * 任务变更证据（Wave 2，只读）。
 *
 * <p>数据源优先级：AG-4 工作区快照 checkpoint &gt; {@code task_steps} 写工具触碰文件。
 * 快照不可用时降级为触碰事实（无 Diff）；Python 快照服务不可达时抛
 * {@link com.verbot.common.exception.ServiceUnavailableException}（对外 503），
 * 不伪装成「没有变更」。</p>
 *
 * <p>owner-only：任务不存在 / 不属于当前用户 / 已软删一律 404（40401，不枚举）。</p>
 */
public interface TaskChangeEvidenceService {

    /**
     * 读取任务变更证据摘要。
     *
     * @param taskId 任务 ID（正整数）
     * @param limit  checkpoint 条数（1..50，null = 默认 20）
     * @param runId  可选 run_id 过滤（UUID；manifest 无 run_id 时返回空列表）
     */
    TaskChangesSummaryData listChanges(long taskId, Integer limit, String runId);

    /**
     * 读取单个 checkpoint 的变更文件与 Diff。
     *
     * @param taskId       任务 ID（正整数）
     * @param checkpointId checkpoint ID（{@code cp_} 前缀）
     * @param path         可选单文件相对路径（用于大 Diff 下钻）
     * @param contextLines unified diff 上下文行数（0..10，null = 默认 3）
     * @param maxChars     Diff 文本上限（1..500000，null = 默认 200000）
     */
    TaskChangeSetData getChangeSet(long taskId, String checkpointId, String path,
                                   Integer contextLines, Integer maxChars);
}