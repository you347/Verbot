package com.verbot.autonomy.inbox.dto;

import java.util.List;

/**
 * 内部到期事件列表（{@code InternalAutonomyInboxListData}）。
 *
 * <p>{@code events} 稳定排序 {@code available_at ASC, id ASC}；内部列表端点无游标参数，
 * 契约中的 {@code next_cursor} 当前恒为 null。</p>
 */
public record InternalAutonomyInboxListData(List<InternalAutonomyInboxItem> events,
                                            String nextCursor) {
}