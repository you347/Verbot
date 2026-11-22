package com.verbot.event.service;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.io.Writer;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 事件离线导出器骨架（WB-3b · AG-6 D3）。
 *
 * <p><b>决策口径</b>：评测/审计只消费 Java 导出的 JSONL 文件，<b>不</b>给 Python 开
 * 业务库直读（D3-A）；本卡只交付可注入的导出能力，不新增 HTTP 端点、不接
 * {@code product_eval}（WB-3c/P8 联调）。</p>
 *
 * <p><b>输出格式</b>（每行一个 JSON 对象）：</p>
 * <pre>
 * {"task_id":42,"session_id":"...","stream_id":"session:...","seq":7,"type":"run_started",
 *  "schema_version":1,"event_id":"evt-...","actor":"java","run_id":"...",
 *  "correlation_id":null,"occurred_at":"...","created_at":"...","payload":{...}}
 * </pre>
 *
 * <p><b>只导出 canonical 行</b>：{@code schema_version>=1 AND stream_seq IS NOT NULL}；
 * legacy 行（schema_version=0）不进入导出，避免把无 seq 的历史行冒充可回放序列
 * （WB-3a §1.4-6）。payload 原样嵌套；正文只以引用 id 出现。</p>
 *
 * <p><b>WB-3c 对齐</b>：过滤/排序改为与 API 共用 {@link CanonicalEventSql}
 * （{@code (stream_id, stream_seq, id)} 升序），保证 JSONL 与
 * {@link EventQueryService} 分页结果逐行同序；并修正真库 DATETIME 返回
 * {@link java.time.LocalDateTime} 时的时间格式。</p>
 */
@Service
public class EventExportService {

    private static final DateTimeFormatter TS = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private static final String SELECT_COLUMNS =
            "id, task_id, run_id, event_type, payload, actor, event_id, stream_id, stream_seq,"
                    + " session_id, correlation_id, schema_version, occurred_at, created_at";

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    public EventExportService(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    /** 导出单任务 canonical 事件（排序同 API：stream_id, stream_seq, id）；返回写入行数。 */
    public long exportTask(long taskId, Writer out) throws IOException {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT " + SELECT_COLUMNS + " FROM task_events"
                        + " WHERE task_id = ? AND " + CanonicalEventSql.FILTER
                        + " " + CanonicalEventSql.ORDER_BY,
                taskId);
        return writeRows(rows, out);
    }

    /** 导出单会话 canonical 事件（排序同 API：stream_id, stream_seq, id）；返回写入行数。 */
    public long exportSession(String sessionId, Writer out) throws IOException {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT " + SELECT_COLUMNS + " FROM task_events"
                        + " WHERE session_id = ? AND " + CanonicalEventSql.FILTER
                        + " " + CanonicalEventSql.ORDER_BY,
                sessionId);
        return writeRows(rows, out);
    }

    private long writeRows(List<Map<String, Object>> rows, Writer out) throws IOException {
        long count = 0;
        for (Map<String, Object> row : rows) {
            out.write(toJsonLine(row));
            out.write('\n');
            count++;
        }
        out.flush();
        return count;
    }

    /** 单行 JSONL（包内可见便于单测；payload 解析失败时降级为字符串，不丢事件）。 */
    String toJsonLine(Map<String, Object> row) {
        Map<String, Object> line = new LinkedHashMap<>();
        line.put("task_id", row.get("task_id"));
        line.put("session_id", row.get("session_id"));
        line.put("stream_id", row.get("stream_id"));
        line.put("seq", row.get("stream_seq"));
        line.put("type", row.get("event_type"));
        line.put("schema_version", row.get("schema_version"));
        line.put("event_id", row.get("event_id"));
        line.put("actor", row.get("actor"));
        line.put("run_id", row.get("run_id"));
        line.put("correlation_id", row.get("correlation_id"));
        line.put("occurred_at", formatTime(row.get("occurred_at")));
        line.put("created_at", formatTime(row.get("created_at")));
        line.put("payload", parsePayload(row.get("payload")));
        try {
            return objectMapper.writeValueAsString(line);
        } catch (RuntimeException e) {
            throw new IllegalStateException("事件导出序列化失败（id=" + row.get("id") + "）", e);
        }
    }

    private Object parsePayload(Object raw) {
        return EventPayloadCodec.parse(objectMapper, raw);
    }

    private static String formatTime(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof Timestamp ts) {
            return ts.toLocalDateTime().format(TS);
        }
        // 真库（Connector/J）对 DATETIME 列返回 LocalDateTime，不是 Timestamp；
        // 不处理会让导出时间变成 ISO 字符串，与 API/文档口径不一致
        if (value instanceof LocalDateTime localDateTime) {
            return localDateTime.format(TS);
        }
        return String.valueOf(value);
    }
}