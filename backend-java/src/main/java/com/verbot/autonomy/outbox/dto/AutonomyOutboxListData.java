package com.verbot.autonomy.outbox.dto;

import java.util.List;

/**
 * 投递箱列表（{@code AutonomyOutboxListData}）。
 *
 * <p>{@code next_cursor} 为不透明游标（当前实现为最后一条行 id 的十进制文本）；
 * {@code null} 表示无更多。</p>
 */
public record AutonomyOutboxListData(List<AutonomyOutboxItem> items, String nextCursor) {
}