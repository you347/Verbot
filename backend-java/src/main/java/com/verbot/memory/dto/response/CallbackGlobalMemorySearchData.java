package com.verbot.memory.dto.response;

import java.util.List;

/**
 * 共享记忆 FULLTEXT 检索结果（LA-2 / LA-07）。
 */
public record CallbackGlobalMemorySearchData(List<CallbackGlobalMemorySearchItem> items) {
}
