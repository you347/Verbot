package com.verbot.spec.dto;

import jakarta.validation.constraints.Size;

/**
 * 更新规格文档请求（部分更新，null = 不修改）。
 *
 * <p>三段正文允许传空字符串以清空内容；标题若传则去空白后不得为空。</p>
 */
public record SpecUpdateRequest(
        @Size(max = 200, message = "不能超过 200 字符") String title,
        @Size(max = 200000, message = "不能超过 200000 字符") String requirement,
        @Size(max = 200000, message = "不能超过 200000 字符") String design,
        @Size(max = 200000, message = "不能超过 200000 字符") String tasks) {
}
