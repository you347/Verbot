package com.verbot.autonomy.goal.dto;

import java.util.List;

/**
 * 目标列表（{@code AutonomyGoalListData}）。
 *
 * <p>{@code next_cursor} 为不透明游标（当前实现为最后一条目标 id 的十进制文本）；
 * {@code null} 表示无更多。空结果返回 {@code items=[]}。</p>
 */
public record AutonomyGoalListData(List<AutonomyGoalView> items, String nextCursor) {
}