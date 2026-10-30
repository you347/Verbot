package com.verbot.task.dto.response;

/**
 * 会话内发消息的响应（2026-10-28）。
 *
 * <p>{@code action} 说明这条消息走了哪条路，前端据此决定是刷新当前任务还是切到新任务：</p>
 * <ul>
 *   <li>{@code input}  —— 续写：最新一条任务处于 waiting_input，消息作为回复提交给它</li>
 *   <li>{@code created} —— 新开：会话里没有可续写的任务，落了一条新任务并已下发执行</li>
 * </ul>
 */
public class SessionMessageData {

    private String sessionId;

    private Long taskId;

    private String status;

    private String action;

    public SessionMessageData() {
    }

    public SessionMessageData(String sessionId, Long taskId, String status, String action) {
        this.sessionId = sessionId;
        this.taskId = taskId;
        this.status = status;
        this.action = action;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getAction() {
        return action;
    }

    public void setAction(String action) {
        this.action = action;
    }
}