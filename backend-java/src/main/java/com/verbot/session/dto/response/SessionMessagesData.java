package com.verbot.session.dto.response;

import com.verbot.conversation.dto.response.ConversationMessage;

import java.util.List;

/**
 * 会话消息历史，对应 {@code contracts/openapi/java-api.yaml#SessionMessagesData}（P4.5）。
 *
 * <p>按 {@code id} 倒序取、升序返回；{@code has_more} 表示还有更早消息，
 * {@code next_before_id} 为本页最旧一条消息的 id（无更多时为 null）。</p>
 */
public class SessionMessagesData {

    private List<ConversationMessage> items;

    private boolean hasMore;

    private Long nextBeforeId;

    public SessionMessagesData() {
    }

    public SessionMessagesData(List<ConversationMessage> items, boolean hasMore, Long nextBeforeId) {
        this.items = items;
        this.hasMore = hasMore;
        this.nextBeforeId = nextBeforeId;
    }

    public List<ConversationMessage> getItems() {
        return items;
    }

    public void setItems(List<ConversationMessage> items) {
        this.items = items;
    }

    public boolean isHasMore() {
        return hasMore;
    }

    public void setHasMore(boolean hasMore) {
        this.hasMore = hasMore;
    }

    public Long getNextBeforeId() {
        return nextBeforeId;
    }

    public void setNextBeforeId(Long nextBeforeId) {
        this.nextBeforeId = nextBeforeId;
    }
}