package com.verbot.autonomy.outbox.dto;

import java.util.List;

/**
 * 内部到期消息列表（{@code InternalAutonomyOutboxListData}）。
 *
 * <p>契约只定义 {@code messages}（无游标字段），端点不提供分页。</p>
 */
public record InternalAutonomyOutboxListData(List<InternalAutonomyOutboxItem> messages) {
}