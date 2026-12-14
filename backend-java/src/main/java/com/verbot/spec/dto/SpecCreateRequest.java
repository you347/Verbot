package com.verbot.spec.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 新建规格文档请求。
 *
 * <p>只有标题必填；三段正文可以先留空，之后再补。</p>
 */
public record SpecCreateRequest(
        @NotBlank(message = "不能为空")
        @Size(max = 200, message = "不能超过 200 字符")
        String title,
        @Size(max = 200000, message = "不能超过 200000 字符") String requirement,
        @Size(max = 200000, message = "不能超过 200000 字符") String design,
        @Size(max = 200000, message = "不能超过 200000 字符") String tasks) {
}
