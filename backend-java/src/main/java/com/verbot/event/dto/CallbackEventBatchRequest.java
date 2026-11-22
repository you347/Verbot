package com.verbot.event.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;

import java.util.List;

/**
 * 批量事件上报请求体（{@code POST /api/v1/callback/events}，WB-3b · AG-6）。
 *
 * <p>批次约束（WB-3a D5）：≤64 条、单条 payload ≤16KB、整批 ≤256KB；超限拒绝，
 * 不静默截断。</p>
 *
 * <p>{@code mode}：</p>
 * <ul>
 *   <li>{@code critical}（缺省）：<b>单批单事务、全有或全无</b>；任一条校验/写入失败
 *       → 4xx/5xx，整批回滚，Effect 重试整批；重复 event_id 按已存在成功返回。</li>
 *   <li>{@code best_effort}：显式开启，逐事件独立事务，200 + accepted/duplicates/rejected；
 *       <b>只允许非关键事件</b>（含关键事件直接 400）。</li>
 * </ul>
 */
public class CallbackEventBatchRequest {

    /** 写入模式：critical（缺省）/ best_effort。 */
    private String mode;

    /** 事件数组（≤64 条；数组顺序即 seq 分配顺序）。 */
    @NotEmpty(message = "不能为空")
    @Valid
    private List<CallbackEventItem> events;

    public String getMode() {
        return mode;
    }

    public void setMode(String mode) {
        this.mode = mode;
    }

    public List<CallbackEventItem> getEvents() {
        return events;
    }

    public void setEvents(List<CallbackEventItem> events) {
        this.events = events;
    }
}