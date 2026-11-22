package com.verbot.event.service;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;

/**
 * {@code task_events.payload} 读取口径（API 与 JSONL 导出共用，WB-3c）。
 *
 * <p>payload 是 JSON 列：合法 JSON 原样嵌套返回；解析失败（历史脏数据/手工写入）降级为
 * 原文字符串，<b>不丢事件</b>。API 与导出必须走同一实现，字段对拍才有意义。</p>
 */
final class EventPayloadCodec {

    private EventPayloadCodec() {
    }

    /** @return {@code null} / JsonNode / 原文字符串 */
    static Object parse(ObjectMapper objectMapper, Object raw) {
        if (raw == null) {
            return null;
        }
        String text = raw instanceof byte[] bytes
                ? new String(bytes, StandardCharsets.UTF_8)
                : String.valueOf(raw);
        try {
            return objectMapper.readTree(text);
        } catch (RuntimeException e) {
            return text;
        }
    }
}