package com.verbot.handoff.support;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** 敏感信息扫描单测（对齐 Python {@code scrub_secrets} 固定启发式）。 */
class HandoffSensitiveScannerTest {

    @Test
    @DisplayName("普通契约文本不命中")
    void cleanPayload() {
        Map<String, Object> payload = basePayload();
        assertEquals(new HandoffSensitiveScanner.Result(false, List.of()),
                HandoffSensitiveScanner.scan(payload));
    }

    @Test
    @DisplayName("Bearer / sk- / JWT / password= 命中，且只返回字段路径")
    void secretShapesAreDetected() {
        assertHit(Map.of("goal", "Authorization: Bearer abcdefghijklmnop"), "$.goal");
        assertHit(Map.of("goal", "api_key: sk-abcdefgh12345678"), "$.goal");
        assertHit(Map.of("goal", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij"),
                "$.goal");
        assertHit(Map.of("next_action", "password=hunter2"), "$.next_action");
    }

    @Test
    @DisplayName("数组中的密钥命中返回带下标路径")
    void nestedArrayPath() {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("source_refs", List.of("ok", "token=abcd1234"));
        HandoffSensitiveScanner.Result result = HandoffSensitiveScanner.scan(payload);
        assertTrue(result.hit());
        assertEquals(List.of("$.source_refs[1]"), result.fieldPaths());
    }

    @Test
    @DisplayName("工具正文/完整对话字段名（tool_result/stdout/messages）命中")
    void forbiddenContentKeys() {
        assertHit(Map.of("tool_result", "raw body"), "$.tool_result");
        assertHit(Map.of("stdout", "line"), "$.stdout");
        assertHit(Map.of("messages", List.of()), "$.messages");
        assertHit(Map.of("nested", Map.of("transcript", "x")), "$.nested.transcript");
    }

    @Test
    @DisplayName("命中结果不含命中值（避免日志二次泄漏）")
    void resultNeverContainsSecretValue() {
        HandoffSensitiveScanner.Result result =
                HandoffSensitiveScanner.scan(Map.of("goal", "Bearer abcdefghijklmnop"));
        assertTrue(result.hit());
        assertFalse(result.toString().contains("abcdefghijklmnop"));
    }

    private static void assertHit(Map<String, Object> payload, String expectedPath) {
        HandoffSensitiveScanner.Result result = HandoffSensitiveScanner.scan(payload);
        assertTrue(result.hit(), "应命中：" + payload.keySet());
        assertTrue(result.fieldPaths().contains(expectedPath), "实际路径=" + result.fieldPaths());
    }

    private static Map<String, Object> basePayload() {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("contract_version", 1);
        payload.put("task_id", 1001);
        payload.put("stage", "waiting_input");
        payload.put("goal", "实现 CLC-R1 H1 Handoff 持久化");
        payload.put("acceptance", List.of("hash 稳定"));
        payload.put("done", List.of(Map.of("key", "s1", "summary", "写测试",
                "evidence_ref", "task_step:1")));
        payload.put("debt", Map.of("ratio", 0.25, "open_omissions", 0, "recipe_hash", ""));
        return payload;
    }
}
