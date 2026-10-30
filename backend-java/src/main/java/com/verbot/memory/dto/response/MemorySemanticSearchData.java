package com.verbot.memory.dto.response;

import java.util.List;

/**
 * 语义检索结果，对应 {@code contracts/openapi/java-api.yaml#MemorySemanticSearchData}（P3 / T38）。
 *
 * @param query 原样回显的查询文本
 * @param scope global / agent
 * @param items 命中项（内容取自本库当前值）
 */
public record MemorySemanticSearchData(String query, String scope, List<MemorySemanticItem> items) {
}
