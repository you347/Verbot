package com.verbot.event.dto;

import com.fasterxml.jackson.annotation.JsonInclude;

import java.util.List;

/**
 * canonical 事件分页响应（WB-3c · W-D8 只读查询）。
 *
 * <p>对应 {@code contracts/openapi/java-api.yaml#EventPageData}：</p>
 * <ul>
 *   <li>{@code events}：按 {@code (stream_id, stream_seq, id)} 升序返回的 canonical 事件；</li>
 *   <li>{@code next_cursor}：不透明游标（base64url(stream_id + ":" + seq)），原样回传
 *       作为下一页的 {@code after}；{@code null}=没有更多。</li>
 * </ul>
 *
 * <p><b>为什么类级 {@code @JsonInclude(ALWAYS)}</b>：全局配置是 {@code non_null}，但本卡
 * 契约明确要求空结果返回 {@code {"events":[],"next_cursor":null}}——{@code next_cursor}
 * 必须在无更多时以显式 null 出现，不能整个键消失。</p>
 */
@JsonInclude(JsonInclude.Include.ALWAYS)
public class EventPageData {

    /** 本页事件（可能为空数组）。 */
    private List<EventItem> events;

    /** 下一页游标；null=无更多。 */
    private String nextCursor;

    public EventPageData() {
    }

    public EventPageData(List<EventItem> events, String nextCursor) {
        this.events = events;
        this.nextCursor = nextCursor;
    }

    public List<EventItem> getEvents() {
        return events;
    }

    public void setEvents(List<EventItem> events) {
        this.events = events;
    }

    public String getNextCursor() {
        return nextCursor;
    }

    public void setNextCursor(String nextCursor) {
        this.nextCursor = nextCursor;
    }
}