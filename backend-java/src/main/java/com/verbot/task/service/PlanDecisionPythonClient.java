package com.verbot.task.service;

import com.verbot.task.dto.request.PlanDecisionPayload;

/**
 * Python 计划决策内部通道（R-02）。
 *
 * <p>接口在 {@code com.verbot.task.service} 而非既有 {@code PythonInternalClient}：
 * R-02 Java 泳道只允许改 {@code com.verbot.task/**}；本接口与实现同包，
 * 避免触碰其它泳道正在使用的 {@code com.verbot.agent.client} 共享接口。</p>
 *
 * <p>实现必须带 {@code X-Internal-Key}（python-internal.yaml 全局安全方案），
 * 且不打印请求体（可能含用户意见文本）。</p>
 */
public interface PlanDecisionPythonClient {

    /**
     * 转发计划决策。
     *
     * @param taskId  任务 ID（Python 以它定位挂起图）
     * @param payload 决策与计划快照
     */
    void submitPlanDecision(long taskId, PlanDecisionPayload payload);
}