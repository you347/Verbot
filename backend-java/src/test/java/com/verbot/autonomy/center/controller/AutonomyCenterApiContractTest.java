package com.verbot.autonomy.center.controller;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.verbot.autonomy.center.dto.AutonomyOverviewView;
import com.verbot.autonomy.center.dto.AutonomyPauseAllData;

import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Autonomy Center API 契约形状测试（K-02）。
 *
 * <p>不启动 Spring 容器：验证全局 Jackson 口径（SNAKE_CASE + non_null）下 DTO 的对外字段，
 * 并核对冻结契约 {@code contracts/openapi/java-api.yaml} 里三端点与 schema 仍在位
 * （契约由本 Lane 独占，但当前版本已含三端点，代码不得与其漂移）。</p>
 */
class AutonomyCenterApiContractTest {

    private static final JsonMapper MAPPER = JsonMapper.builder()
            .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
            .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
            .build();

    @Test
    @DisplayName("AutonomyOverview：字段名/snake_case 与契约 required 一致，不含内部字段")
    void overviewShape() {
        AutonomyOverviewView view = new AutonomyOverviewView(
                2, 1, 3, 4, 5, 1, 2, true, "L2",
                Map.of("tokens", 1000), Map.of("start", "22:00", "end", "08:00"),
                LocalDateTime.of(2026, 11, 30, 9, 0));

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(view));

        assertEquals(List.of("active_goals", "paused_goals", "pending_proposals",
                        "pending_inbox", "pending_outbox", "failed_outbox", "dead_outbox",
                        "autonomy_paused", "autonomy_level", "budget_json", "dnd_json",
                        "next_action_at"),
                List.copyOf(json.propertyNames()));
        assertEquals(2, json.get("active_goals").asInt());
        assertEquals(1, json.get("paused_goals").asInt());
        assertEquals(3, json.get("pending_proposals").asInt());
        assertEquals(4, json.get("pending_inbox").asInt());
        assertEquals(5, json.get("pending_outbox").asInt());
        assertEquals(1, json.get("failed_outbox").asInt());
        assertEquals(2, json.get("dead_outbox").asInt());
        assertTrue(json.get("autonomy_paused").asBoolean());
        assertEquals("L2", json.get("autonomy_level").asText());
        assertEquals("22:00", json.get("dnd_json").get("start").asText());
        assertEquals("2026-11-30T09:00:00", json.get("next_action_at").asText());
        assertFalse(json.has("user_id"));
        assertFalse(json.has("claimed_by"));
        assertFalse(json.has("dedupe_key"));
    }

    @Test
    @DisplayName("AutonomyOverview：可空字段为 null 时不输出（non_null），必填计数始终输出")
    void overviewOmitsNullOptionals() {
        AutonomyOverviewView view = new AutonomyOverviewView(
                0, 0, 0, 0, 0, 0, 0, false, "L2", null, null, null);

        JsonNode json = MAPPER.readTree(MAPPER.writeValueAsString(view));

        assertFalse(json.has("budget_json"));
        assertFalse(json.has("dnd_json"));
        assertFalse(json.has("next_action_at"));
        assertTrue(json.has("active_goals"));
        assertTrue(json.has("autonomy_paused"));
    }

    @Test
    @DisplayName("AutonomyPauseAllData：paused/affected_goals/affected_policies（影响行数，不是总量）")
    void pauseAllShape() {
        JsonNode paused = MAPPER.readTree(
                MAPPER.writeValueAsString(new AutonomyPauseAllData(true, 2, 1)));
        assertEquals(List.of("paused", "affected_goals", "affected_policies"),
                List.copyOf(paused.propertyNames()));
        assertTrue(paused.get("paused").asBoolean());
        assertEquals(2, paused.get("affected_goals").asInt());
        assertEquals(1, paused.get("affected_policies").asInt());

        JsonNode idempotent = MAPPER.readTree(
                MAPPER.writeValueAsString(new AutonomyPauseAllData(false, 0, 0)));
        assertEquals(0, idempotent.get("affected_goals").asInt());
        assertEquals(0, idempotent.get("affected_policies").asInt());
    }

    @Test
    @DisplayName("冻结契约：三端点与 schema required 仍在位（代码与契约不漂移）")
    void contractDeclaresCenterEndpoints() throws IOException {
        Path contract = Path.of("..", "contracts", "openapi", "java-api.yaml");
        Assumptions.assumeTrue(Files.exists(contract), "契约文件不在预期路径：" + contract);
        String yaml = Files.readString(contract, StandardCharsets.UTF_8);

        assertTrue(yaml.contains("/api/v1/autonomy/overview:"));
        assertTrue(yaml.contains("operationId: autonomyOverview"));
        assertTrue(yaml.contains("/api/v1/autonomy/pause-all:"));
        assertTrue(yaml.contains("operationId: autonomyPauseAll"));
        assertTrue(yaml.contains("/api/v1/autonomy/resume-all:"));
        assertTrue(yaml.contains("operationId: autonomyResumeAll"));

        String overview = section(yaml, "    AutonomyOverview:");
        for (String field : List.of("active_goals", "paused_goals", "pending_proposals",
                "pending_inbox", "pending_outbox", "failed_outbox", "dead_outbox",
                "autonomy_paused", "autonomy_level")) {
            assertTrue(overview.contains("        " + field + ":"),
                    "AutonomyOverview 缺字段：" + field);
        }

        String pauseAll = section(yaml, "    AutonomyPauseAllData:");
        assertTrue(pauseAll.contains("        paused:"));
        assertTrue(pauseAll.contains("        affected_goals:"));
        assertTrue(pauseAll.contains("        affected_policies:"));
    }

    /** 取某个 schema 段落到下一个同级键（恰好 4 空格缩进）为止；只做存在性断言，不解析 YAML。 */
    private static String section(String yaml, String header) {
        int start = yaml.indexOf(header);
        assertTrue(start >= 0, "缺少契约段：" + header);
        int cursor = start + header.length();
        while (true) {
            int nextLine = yaml.indexOf("\n    ", cursor);
            if (nextLine < 0) {
                return yaml.substring(start);
            }
            int afterIndent = nextLine + 5;
            if (afterIndent >= yaml.length() || yaml.charAt(afterIndent) != ' ') {
                return yaml.substring(start, nextLine);
            }
            cursor = nextLine + 1;
        }
    }
}
