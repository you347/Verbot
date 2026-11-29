package com.verbot.tool.cache.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;

/**
 * 工具结果缓存指标增量（Python → Java，H4-01）。
 *
 * <p>三个字段都是**自上次上报以来的增量**，不是累计值；单批上限 100000，
 * 超出视为异常（防止客户端 bug 把计数器打成天文数字）。</p>
 */
public record ToolCacheMetricsRequest(
        @NotNull @Min(0) @Max(100_000) Long hits,
        @NotNull @Min(0) @Max(100_000) Long misses,
        @NotNull @Min(0) @Max(100_000) Long bypasses) {
}
