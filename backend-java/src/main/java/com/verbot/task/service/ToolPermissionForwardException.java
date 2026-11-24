package com.verbot.task.service;

/**
 * Python 侧审批回执转发失败（V2-A1）。
 *
 * <p>{@code upstreamStatus == null} 表示连接失败/超时（可重试）；非空表示 Python
 * 返回了具体 HTTP 状态（404=已超时/已结束，409=绑定不符/决定冲突，其余按上游失败）。</p>
 */
public class ToolPermissionForwardException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final Integer upstreamStatus;

    public ToolPermissionForwardException(Integer upstreamStatus, String message) {
        super(message);
        this.upstreamStatus = upstreamStatus;
    }

    public Integer getUpstreamStatus() {
        return upstreamStatus;
    }
}