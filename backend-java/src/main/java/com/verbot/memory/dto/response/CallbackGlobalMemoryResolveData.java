package com.verbot.memory.dto.response;

import java.util.List;

/**
 * 共享记忆权威回读结果（CLC-R1 / R1-A，01 §3.1）。
 *
 * @param items 当前仍可见的记忆（approved、未删除、未过期）；未命中的 ID 不返回
 */
public record CallbackGlobalMemoryResolveData(List<CallbackGlobalMemoryResolveItem> items) {
}
