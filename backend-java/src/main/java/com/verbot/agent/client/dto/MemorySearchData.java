package com.verbot.agent.client.dto;

import java.util.List;

/**
 * Python 语义检索响应中的 data，对应 {@code python-internal.yaml#MemorySearchItem} 列表（P3 / T38）。
 *
 * <p>只用于内部传输：{@code content} 仅作兜底，Java 对外返回前会按 {@code memory_id}
 * 回查本库，以数据库当前值为准。</p>
 */
public class MemorySearchData {

    private List<Item> items;

    public List<Item> getItems() {
        return items;
    }

    public void setItems(List<Item> items) {
        this.items = items;
    }

    /** 单条命中。 */
    public static class Item {

        private long memoryId;

        private String memoryType;

        private Long agentId;

        private String content;

        private Double distance;

        public long getMemoryId() {
            return memoryId;
        }

        public void setMemoryId(long memoryId) {
            this.memoryId = memoryId;
        }

        public String getMemoryType() {
            return memoryType;
        }

        public void setMemoryType(String memoryType) {
            this.memoryType = memoryType;
        }

        public Long getAgentId() {
            return agentId;
        }

        public void setAgentId(Long agentId) {
            this.agentId = agentId;
        }

        public String getContent() {
            return content;
        }

        public void setContent(String content) {
            this.content = content;
        }

        public Double getDistance() {
            return distance;
        }

        public void setDistance(Double distance) {
            this.distance = distance;
        }
    }
}
