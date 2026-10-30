package com.verbot.memory.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 追加共享短期记忆请求体，对应 {@code contracts/openapi/java-api.yaml#memoryCreateGlobalShortTerm}。
 *
 * <p>用户显式追加，写入时 {@code source} 固定为 {@code manual}。</p>
 *
 * @param content 上下文纯文本（1–500 字）
 */
public record GlobalShortTermCreateRequest(
        @NotBlank(message = "content 不能为空")
        @Size(max = 500, message = "content 长度不能超过 500")
        String content) {
}