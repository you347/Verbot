package com.verbot.autonomy.inbox.dto;

import java.util.List;

/**
 * 收件箱列表（{@code AutonomyInboxListData}）。
 *
 * <p>{@code next_cursor} 为不透明游标（当前实现为最后一条行 id 的十进制文本）；
 * {@code null} 表示无更多。</p>
 */
public record AutonomyInboxListData(List<AutonomyInboxItem> items, String nextCursor) {
}