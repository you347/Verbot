package com.verbot.task.service;

/**
 * Python 审批回执客户端（V2-A1）。
 *
 * <p>抽接口便于 service 单测断言「转发必须携带 request_id + args_hash + policy_version + tool」；
 * 真实实现见 {@link HttpToolPermissionPythonClient}。</p>
 */
public interface ToolPermissionPythonClient {

    /**
     * 转发用户决定到 Python 挂起的审批请求。
     *
     * @throws ToolPermissionForwardException 连接失败或 Python 返回非 2xx（带 upstreamStatus）
     */
    void submitDecision(long approvalTaskId, ToolPermissionDecisionPayload payload);
}