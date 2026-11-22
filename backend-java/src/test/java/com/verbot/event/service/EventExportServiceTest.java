package com.verbot.event.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.StringWriter;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;

/**
 * {@link EventExportService} 单元测试（WB-3b D3 骨架）：JSONL 行格式与 canonical 过滤。
 */
@ExtendWith(MockitoExtension.class)
class EventExportServiceTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private static Map<String, Object> row() {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 11L);
        row.put("task_id", 42L);
        row.put("run_id", "run-1");
        row.put("event_type", "run_started");
        row.put("payload", "{\"state\":\"running\"}");
        row.put("actor", "java");
        row.put("event_id", "evt-0123456789abcdef0123456789abcdef");
        row.put("stream_id", "session:s-1");
        row.put("stream_seq", 7L);
        row.put("session_id", "s-1");
        row.put("correlation_id", null);
        row.put("schema_version", 1);
        row.put("occurred_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 22, 10, 30, 5)));
        row.put("created_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 22, 10, 30, 6)));
        return row;
    }

    @Test
    @DisplayName("JSONL 行：seq/type/schema_version/payload 为嵌套对象，snake_case 字段")
    void toJsonLine_containsCanonicalFields() {
        EventExportService service = new EventExportService(jdbcTemplate, objectMapper);

        String line = service.toJsonLine(row());
        JsonNode node = objectMapper.readTree(line);

        assertEquals(42L, node.get("task_id").asLong());
        assertEquals("session:s-1", node.get("stream_id").asText());
        assertEquals(7L, node.get("seq").asLong());
        assertEquals("run_started", node.get("type").asText());
        assertEquals(1, node.get("schema_version").asInt());
        assertEquals("running", node.get("payload").get("state").asText());
        assertTrue(node.has("occurred_at"));
        assertTrue(node.has("created_at"));
    }

    @Test
    @DisplayName("exportTask：按 task 查询 canonical 行并逐行写 JSONL，返回行数")
    void exportTask_writesJsonl() throws Exception {
        when(jdbcTemplate.queryForList(anyString(), eq(42L))).thenReturn(List.of(row(), row()));
        EventExportService service = new EventExportService(jdbcTemplate, objectMapper);

        StringWriter out = new StringWriter();
        long count = service.exportTask(42L, out);

        assertEquals(2, count);
        assertEquals(2, out.toString().lines().count());
        assertTrue(out.toString().contains("\"type\":\"run_started\""));
    }
}