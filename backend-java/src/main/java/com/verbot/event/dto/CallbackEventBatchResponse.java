package com.verbot.event.dto;

import java.util.ArrayList;
import java.util.List;

/**
 * 批量事件上报响应体（{@code POST /api/v1/callback/events}）。
 *
 * <p>关键模式（critical）成功时 {@code rejected} 恒为 0；best_effort 模式下
 * 逐事件给出 {@code accepted / duplicate / rejected}，被拒绝项带 {@code error}。</p>
 */
public class CallbackEventBatchResponse {

    /** 实际生效的模式：critical / best_effort。 */
    private String mode;

    private int accepted;

    private int duplicates;

    private int rejected;

    private List<EventResult> events = new ArrayList<>();

    public static CallbackEventBatchResponse of(String mode) {
        CallbackEventBatchResponse response = new CallbackEventBatchResponse();
        response.setMode(mode);
        return response;
    }

    public void addResult(EventResult result) {
        events.add(result);
        switch (result.getStatus()) {
            case EventResult.STATUS_ACCEPTED -> accepted++;
            case EventResult.STATUS_DUPLICATE -> duplicates++;
            default -> rejected++;
        }
    }

    public String getMode() {
        return mode;
    }

    public void setMode(String mode) {
        this.mode = mode;
    }

    public int getAccepted() {
        return accepted;
    }

    public void setAccepted(int accepted) {
        this.accepted = accepted;
    }

    public int getDuplicates() {
        return duplicates;
    }

    public void setDuplicates(int duplicates) {
        this.duplicates = duplicates;
    }

    public int getRejected() {
        return rejected;
    }

    public void setRejected(int rejected) {
        this.rejected = rejected;
    }

    public List<EventResult> getEvents() {
        return events;
    }

    public void setEvents(List<EventResult> events) {
        this.events = events;
    }

    /** 单条事件结果。 */
    public static class EventResult {

        public static final String STATUS_ACCEPTED = "accepted";
        public static final String STATUS_DUPLICATE = "duplicate";
        public static final String STATUS_REJECTED = "rejected";

        private String eventId;
        private String eventType;
        private String streamId;
        private Long streamSeq;
        private String status;
        private String error;

        public static EventResult accepted(String eventId, String eventType, String streamId, long seq) {
            EventResult result = new EventResult();
            result.eventId = eventId;
            result.eventType = eventType;
            result.streamId = streamId;
            result.streamSeq = seq;
            result.status = STATUS_ACCEPTED;
            return result;
        }

        public static EventResult duplicate(String eventId, String eventType, String streamId, Long seq) {
            EventResult result = new EventResult();
            result.eventId = eventId;
            result.eventType = eventType;
            result.streamId = streamId;
            result.streamSeq = seq;
            result.status = STATUS_DUPLICATE;
            return result;
        }

        public static EventResult rejected(String eventId, String eventType, String error) {
            EventResult result = new EventResult();
            result.eventId = eventId;
            result.eventType = eventType;
            result.status = STATUS_REJECTED;
            result.error = error;
            return result;
        }

        public String getEventId() {
            return eventId;
        }

        public void setEventId(String eventId) {
            this.eventId = eventId;
        }

        public String getEventType() {
            return eventType;
        }

        public void setEventType(String eventType) {
            this.eventType = eventType;
        }

        public String getStreamId() {
            return streamId;
        }

        public void setStreamId(String streamId) {
            this.streamId = streamId;
        }

        public Long getStreamSeq() {
            return streamSeq;
        }

        public void setStreamSeq(Long streamSeq) {
            this.streamSeq = streamSeq;
        }

        public String getStatus() {
            return status;
        }

        public void setStatus(String status) {
            this.status = status;
        }

        public String getError() {
            return error;
        }

        public void setError(String error) {
            this.error = error;
        }
    }
}