package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 记忆索引重建请求体，对应 {@code python-internal.yaml#MemoryReindexRequest}（W3-A）。
 *
 * <p>字段经 Jackson snake_case 序列化为
 * {@code {"user_id":1,"items":[{"memory_id":7,"content":"...","category":"..."}]}}。</p>
 */
public class MemoryReindexPayload {

    private long userId;

    private List<Item> items;

    public MemoryReindexPayload() {
    }

    public MemoryReindexPayload(long userId, List<Item> items) {
        this.userId = userId;
        this.items = items;
    }

    public long getUserId() {
        return userId;
    }

    public void setUserId(long userId) {
        this.userId = userId;
    }

    public List<Item> getItems() {
        return items;
    }

    public void setItems(List<Item> items) {
        this.items = items;
    }

    /** 单条待重建记忆。 */
    public static class Item {

        private long memoryId;

        private String content;

        private String category;

        public Item() {
        }

        public Item(long memoryId, String content, String category) {
            this.memoryId = memoryId;
            this.content = content;
            this.category = category;
        }

        public long getMemoryId() {
            return memoryId;
        }

        public void setMemoryId(long memoryId) {
            this.memoryId = memoryId;
        }

        public String getContent() {
            return content;
        }

        public void setContent(String content) {
            this.content = content;
        }

        public String getCategory() {
            return category;
        }

        public void setCategory(String category) {
            this.category = category;
        }
    }
}
