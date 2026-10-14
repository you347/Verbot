package com.verbot.notification.dto.response;

/**
 * 未读数量响应 data，对应 {@code contracts/openapi/java-api.yaml#UnreadCountData}（文档 10.4）：{@code count}。
 */
public class UnreadCountData {

    private Integer count;

    public UnreadCountData() {
    }

    public UnreadCountData(Integer count) {
        this.count = count;
    }

    public Integer getCount() {
        return count;
    }

    public void setCount(Integer count) {
        this.count = count;
    }
}
