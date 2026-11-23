package com.verbot.event.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * canonical 事件只读查询（WB-3c · W-D8 已签口径）。
 *
 * <p><b>范围</b>：仅当前登录用户自己的 task/session；不存在/越权/已软删统一
 * 40401（不枚举，不泄露存在性）。只读：不写回业务表、不新增 WS。</p>
 *
 * <p><b>过滤</b>：只返回 canonical 行（{@code schema_version >= 1 AND stream_seq IS NOT NULL}），
 * legacy 行不进入 API/分页。task 端点按 {@code task_id} 过滤（正常事件落
 * {@code session:{session_id}} 流、legacy 无会话任务落 {@code task:{task_id}} 流，不假设
 * 一定在 task 流）；session 端点按 {@code session_id} 过滤，并以
 * {@code stream_id = session:{session_id}} 对齐 {@code uk_task_events_stream_seq} 索引
 * （写侧 stream 由同一个 {@code tasks.session_id} 推导且不可变，两条谓词等价）。</p>
 *
 * <p><b>游标</b>：opaque {@code base64url(stream_id + ":" + seq)}；无游标=从头；
 * 查询按 {@code (stream_id, stream_seq, id)} 升序，取
 * {@code (stream_id, stream_seq) > (cursor.stream_id, cursor.seq)}（task 端点，多 stream 时
 * 元组推进）或 {@code stream_seq > cursor.seq}（session 端点，单 stream）；多取 1 条判定
 * 是否还有下一页。同一游标重试返回同一窗口（事件日志只追加，无写侧并发改变历史时）。
 * 不承诺跨 stream 全序。</p>
 *
 * <p><b>参数</b>：{@code after} 非法/伪造 400；{@code limit} 默认 100、范围 1~500，
 * 越界/非整数 400；{@code types} 逗号分隔、必须是已登记类型，未登记/空段 400；
 * 空结果 200 + {@code {"events":[],"next_cursor":null}}。</p>
 *
 * <p><b>WB-7 additive 归属</b>：查询 join {@code tasks}（self + parent）派生
 * {@code agent_run_id}/{@code parent_task_id}/{@code parent_agent_id}；事件 payload 与
 * 写侧零改动；父任务行缺失/legacy 行保持 null（不伪造）。join 后 task_events 列
 * 一律以 {@code te.} 限定，排序语义不变（{@link CanonicalEventSql#orderBy(String)}）。</p>
 */
@Service
public class EventQueryService {

    /** 默认每页条数（W-D8）。 */
    public static final int DEFAULT_LIMIT = 100;

    /** 单页上限（W-D8：≤500，超过 400，不静默截断）。 */
    public static final int MAX_LIMIT = 500;

    private static final int SESSION_ID_MAX_LENGTH = 64;

    private static final int STREAM_ID_MAX_LENGTH = 96;

    /** 游标原文长度上限（正常游标 base64 后 < 200 字符；超长直接 400，防放大）。 */
    private static final int CURSOR_MAX_CHARS = 512;

    private static final String SELECT_EVENT_COLUMNS =
            "te.id, te.task_id, te.run_id, te.event_type, te.payload, te.actor, te.event_id,"
                    + " te.stream_id, te.stream_seq, te.session_id, te.agent_id,"
                    + " te.correlation_id, te.schema_version, te.occurred_at,"
                    + " t.parent_task_id, p.agent_id AS parent_agent_id";

    /**
     * WB-7 归属读侧派生（D5）：join 自身 tasks 行取 {@code parent_task_id}，再 join 父任务行
     * 取 {@code parent_agent_id}。**只读**，不改事件 payload/写侧；任务行缺失（legacy）
     * 时两列为 null（不伪造）。task_events 全部列必须带 {@code te.} 别名限定
     * （tasks/session_id 等同名列会歧义）。
     */
    private static final String FROM_EVENTS =
            " FROM task_events te"
                    + " LEFT JOIN tasks t ON t.id = te.task_id"
                    + " LEFT JOIN tasks p ON p.id = t.parent_task_id";

    private static final String SELECT_OWNED_SESSION =
            "SELECT user_id, is_deleted FROM sessions WHERE session_id = ?";

    private static final String SELECT_OWNED_TASK =
            "SELECT user_id, is_deleted FROM tasks WHERE id = ?";

    /**
     * 游标 stream 归属校验（task 端点）：该 stream 必须真的存在当前任务的 canonical 行，
     * 否则视为伪造/跨资源游标 → 400。
     */
    private static final String SELECT_TASK_STREAM_EXISTS =
            "SELECT 1 FROM task_events WHERE task_id = ? AND stream_id = ? AND "
                    + CanonicalEventSql.FILTER + " LIMIT 1";

    private final JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper;

    public EventQueryService(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    // ---------------------------------------------------------------------
    // 公开入口（字符串参数在服务层校验，保证非法输入 400 而不是 Spring 绑定 500）
    // ---------------------------------------------------------------------

    /**
     * 任务 canonical 事件分页。
     *
     * @param taskIdRaw 路径参数 {@code task_id}（正整数）
     * @param afterRaw  上一页 {@code next_cursor} 原样回传；空=从头
     * @param limitRaw  每页条数，缺省 100，1~500
     * @param typesRaw  逗号分隔的事件类型；空/缺省=全部
     */
    public EventPageData listTaskEvents(String taskIdRaw, String afterRaw,
                                        String limitRaw, String typesRaw) {
        return listTaskEvents(requireLoginUserId(), taskIdRaw, afterRaw, limitRaw, typesRaw);
    }

    /** 任务事件分页（包内可见便于真库测试绕过 SaToken；归属仍强制校验）。 */
    EventPageData listTaskEvents(long userId, String taskIdRaw, String afterRaw,
                                 String limitRaw, String typesRaw) {
        long taskId = parseTaskId(taskIdRaw);
        requireOwnedTask(userId, taskId);
        int limit = parseLimit(limitRaw);
        List<String> types = parseTypes(typesRaw);
        EventCursor cursor = parseCursor(afterRaw);

        if (cursor != null && !taskStreamExists(taskId, cursor.streamId())) {
            throw invalid("after 游标非法：stream 不属于该任务的 canonical 事件");
        }
        QueryPlan plan = taskQuery(taskId, cursor, types, limit);
        return toPage(jdbcTemplate.queryForList(plan.sql(), plan.args().toArray()), limit);
    }

    /**
     * 会话 canonical 事件分页（只读当前用户自己的会话）。
     *
     * @param sessionIdRaw 路径参数 {@code session_id}（1~64 字符）
     * @param afterRaw     上一页 {@code next_cursor} 原样回传；空=从头
     * @param limitRaw     每页条数，缺省 100，1~500
     * @param typesRaw     逗号分隔的事件类型；空/缺省=全部
     */
    public EventPageData listSessionEvents(String sessionIdRaw, String afterRaw,
                                           String limitRaw, String typesRaw) {
        return listSessionEvents(requireLoginUserId(), sessionIdRaw, afterRaw, limitRaw, typesRaw);
    }

    /** 会话事件分页（包内可见便于真库测试绕过 SaToken；归属仍强制校验）。 */
    EventPageData listSessionEvents(long userId, String sessionIdRaw, String afterRaw,
                                    String limitRaw, String typesRaw) {
        String sessionId = requireOwnedSession(userId, sessionIdRaw);
        int limit = parseLimit(limitRaw);
        List<String> types = parseTypes(typesRaw);
        EventCursor cursor = parseCursor(afterRaw);

        String streamId = "session:" + sessionId;
        if (cursor != null && !streamId.equals(cursor.streamId())) {
            throw invalid("after 游标非法：不属于该会话的 canonical 事件流");
        }
        QueryPlan plan = sessionQuery(sessionId, streamId, cursor, types, limit);
        return toPage(jdbcTemplate.queryForList(plan.sql(), plan.args().toArray()), limit);
    }

    // ---------------------------------------------------------------------
    // 查询构造
    // ---------------------------------------------------------------------

    private QueryPlan taskQuery(long taskId, EventCursor cursor, List<String> types, int limit) {
        StringBuilder sql = new StringBuilder("SELECT ").append(SELECT_EVENT_COLUMNS)
                .append(FROM_EVENTS)
                .append(" WHERE te.task_id = ? AND ").append(CanonicalEventSql.FILTER);
        List<Object> args = new ArrayList<>();
        args.add(taskId);
        appendTypesFilter(sql, args, types);
        if (cursor != null) {
            // 多 stream 元组推进：先 stream_id，再同 stream 内的 stream_seq
            sql.append(" AND (te.stream_id > ? OR (te.stream_id = ? AND te.stream_seq > ?))");
            args.add(cursor.streamId());
            args.add(cursor.streamId());
            args.add(cursor.seq());
        }
        appendOrderAndLimit(sql, limit);
        return new QueryPlan(sql.toString(), args);
    }

    private QueryPlan sessionQuery(String sessionId, String streamId, EventCursor cursor,
                                   List<String> types, int limit) {
        StringBuilder sql = new StringBuilder("SELECT ").append(SELECT_EVENT_COLUMNS)
                .append(FROM_EVENTS)
                .append(" WHERE te.session_id = ? AND te.stream_id = ? AND ")
                .append(CanonicalEventSql.FILTER);
        List<Object> args = new ArrayList<>();
        args.add(sessionId);
        args.add(streamId);
        appendTypesFilter(sql, args, types);
        if (cursor != null) {
            sql.append(" AND te.stream_seq > ?");
            args.add(cursor.seq());
        }
        appendOrderAndLimit(sql, limit);
        return new QueryPlan(sql.toString(), args);
    }

    private static void appendTypesFilter(StringBuilder sql, List<Object> args, List<String> types) {
        if (types.isEmpty()) {
            return;
        }
        sql.append(" AND te.event_type IN (");
        for (int i = 0; i < types.size(); i++) {
            if (i > 0) {
                sql.append(", ");
            }
            sql.append('?');
        }
        sql.append(')');
        args.addAll(types);
    }

    private static void appendOrderAndLimit(StringBuilder sql, int limit) {
        // limit 已校验为 1~500 的整数，内联无注入面；多取 1 条探测下一页
        sql.append(' ').append(CanonicalEventSql.orderBy("te")).append(" LIMIT ").append(limit + 1);
    }

    /** 简单 SQL+参数载体（避免引入新依赖）。 */
    private record QueryPlan(String sql, List<Object> args) {
    }

    // ---------------------------------------------------------------------
    // 行映射与分页
    // ---------------------------------------------------------------------

    private EventPageData toPage(List<Map<String, Object>> rows, int limit) {
        boolean hasMore = rows.size() > limit;
        List<Map<String, Object>> pageRows = hasMore ? rows.subList(0, limit) : rows;
        List<EventItem> events = new ArrayList<>(pageRows.size());
        for (Map<String, Object> row : pageRows) {
            events.add(toItem(row));
        }
        String nextCursor = null;
        if (hasMore && !events.isEmpty()) {
            EventItem last = events.get(events.size() - 1);
            nextCursor = encodeCursor(last.getStreamId(), last.getSeq());
        }
        return new EventPageData(events, nextCursor);
    }

    private EventItem toItem(Map<String, Object> row) {
        EventItem item = new EventItem();
        item.setEventId(toStringValue(row.get("event_id")));
        item.setStreamId(toStringValue(row.get("stream_id")));
        item.setSeq(toLong(row.get("stream_seq")));
        item.setType(toStringValue(row.get("event_type")));
        item.setActor(toStringValue(row.get("actor")));
        item.setTaskId(toLong(row.get("task_id")));
        item.setSessionId(toStringValue(row.get("session_id")));
        item.setRunId(toStringValue(row.get("run_id")));
        // WB-7 D1/D5 读侧派生：agent_run_id = run_id；父归属 join tasks 派生，null 不伪造
        item.setAgentRunId(toStringValue(row.get("run_id")));
        item.setAgentId(toLong(row.get("agent_id")));
        item.setParentTaskId(toLong(row.get("parent_task_id")));
        item.setParentAgentId(toLong(row.get("parent_agent_id")));
        item.setCorrelationId(toStringValue(row.get("correlation_id")));
        item.setOccurredAt(toLocalDateTime(row.get("occurred_at")));
        item.setPayload(EventPayloadCodec.parse(objectMapper, row.get("payload")));
        return item;
    }

    // ---------------------------------------------------------------------
    // 游标
    // ---------------------------------------------------------------------

    /** 单 stream 游标坐标（W-D8：cursor 至少含 stream_id + seq）。 */
    record EventCursor(String streamId, long seq) {
    }

    /** opaque 游标：base64url(stream_id + ":" + seq)，无 padding。 */
    static String encodeCursor(String streamId, long seq) {
        String raw = streamId + ":" + seq;
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    /**
     * 解码并校验游标。stream_id 必须形如 {@code session:*}/{@code task:*}，
     * seq 必须为正整数；格式非法一律 400。
     */
    static EventCursor decodeCursor(String raw) {
        String text = raw == null ? "" : raw.trim();
        if (text.isEmpty() || text.length() > CURSOR_MAX_CHARS) {
            throw invalid("after 游标非法");
        }
        String decoded;
        try {
            decoded = new String(Base64.getUrlDecoder().decode(text), StandardCharsets.UTF_8);
        } catch (RuntimeException urlSafeFailure) {
            try {
                decoded = new String(Base64.getDecoder().decode(text), StandardCharsets.UTF_8);
            } catch (RuntimeException standardFailure) {
                throw invalid("after 游标非法（不是合法的 base64 游标）");
            }
        }
        int separator = decoded.lastIndexOf(':');
        if (separator <= 0 || separator == decoded.length() - 1) {
            throw invalid("after 游标非法（缺少 stream_id/seq）");
        }
        String streamId = decoded.substring(0, separator);
        if (streamId.length() > STREAM_ID_MAX_LENGTH
                || (!streamId.startsWith("session:") && !streamId.startsWith("task:"))) {
            throw invalid("after 游标非法（stream_id 不合法）");
        }
        long seq;
        try {
            seq = Long.parseLong(decoded.substring(separator + 1));
        } catch (NumberFormatException e) {
            throw invalid("after 游标非法（seq 不是整数）");
        }
        if (seq < 1) {
            throw invalid("after 游标非法（seq 必须为正整数）");
        }
        return new EventCursor(streamId, seq);
    }

    private static EventCursor parseCursor(String afterRaw) {
        return StringUtils.hasText(afterRaw) ? decodeCursor(afterRaw) : null;
    }

    // ---------------------------------------------------------------------
    // 参数校验
    // ---------------------------------------------------------------------

    private static long parseTaskId(String raw) {
        if (!StringUtils.hasText(raw)) {
            throw invalid("task_id 必须为正整数");
        }
        long taskId;
        try {
            taskId = Long.parseLong(raw.trim());
        } catch (NumberFormatException e) {
            throw invalid("task_id 必须为正整数");
        }
        if (taskId <= 0) {
            throw invalid("task_id 必须为正整数");
        }
        return taskId;
    }

    private static int parseLimit(String raw) {
        if (!StringUtils.hasText(raw)) {
            return DEFAULT_LIMIT;
        }
        int limit;
        try {
            limit = Integer.parseInt(raw.trim());
        } catch (NumberFormatException e) {
            throw invalid("limit 必须为 1~" + MAX_LIMIT + " 的整数");
        }
        if (limit < 1 || limit > MAX_LIMIT) {
            throw invalid("limit 取值范围为 1~" + MAX_LIMIT);
        }
        return limit;
    }

    private static List<String> parseTypes(String raw) {
        if (!StringUtils.hasText(raw)) {
            return List.of();
        }
        Set<String> types = new LinkedHashSet<>();
        for (String part : raw.split(",", -1)) {
            String type = part.trim();
            if (type.isEmpty()) {
                throw invalid("types 不能包含空的事件类型");
            }
            if (!EventRegistry.isKnown(type)) {
                throw invalid("未登记的事件类型：" + type
                        + "（见 contracts/events/canonical-events.yaml）");
            }
            types.add(type);
        }
        return List.copyOf(types);
    }

    // ---------------------------------------------------------------------
    // 归属校验（统一 40401，不区分“不存在/非本人/已软删”以避免枚举）
    // ---------------------------------------------------------------------

    private void requireOwnedTask(long userId, long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(SELECT_OWNED_TASK, taskId);
        if (rows.isEmpty() || !isOwned(rows.get(0), userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
    }

    private String requireOwnedSession(long userId, String sessionIdRaw) {
        if (!StringUtils.hasText(sessionIdRaw)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        String sessionId = sessionIdRaw.trim();
        if (sessionId.length() > SESSION_ID_MAX_LENGTH) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(SELECT_OWNED_SESSION, sessionId);
        if (rows.isEmpty() || !isOwned(rows.get(0), userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return sessionId;
    }

    /** 行归属：user_id 必须等于当前用户，且未软删（is_deleted 缺省按未删除处理）。 */
    private static boolean isOwned(Map<String, Object> row, long userId) {
        Long ownerId = toLong(row.get("user_id"));
        Integer deleted = toInteger(row.get("is_deleted"));
        return ownerId != null && ownerId == userId && (deleted == null || deleted == 0);
    }

    private boolean taskStreamExists(long taskId, String streamId) {
        return !jdbcTemplate.queryForList(SELECT_TASK_STREAM_EXISTS, taskId, streamId).isEmpty();
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    // ---------------------------------------------------------------------
    // 类型转换
    // ---------------------------------------------------------------------

    private static LocalDateTime toLocalDateTime(Object raw) {
        if (raw instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        if (raw instanceof LocalDateTime localDateTime) {
            return localDateTime;
        }
        return null;
    }

    private static Long toLong(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Number number) {
            return number.longValue();
        }
        return Long.valueOf(String.valueOf(raw));
    }

    private static Integer toInteger(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Number number) {
            return number.intValue();
        }
        return Integer.valueOf(String.valueOf(raw));
    }

    private static String toStringValue(Object raw) {
        return raw == null ? null : String.valueOf(raw);
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, message);
    }
}