package com.verbot.event.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.HexFormat;

/**
 * canonical 事件存储（WB-3b · AG-6 D1/D2/D9）。
 *
 * <p><b>职责</b>：把一条事件写入 {@code task_events}（唯一 canonical 日志），负责：</p>
 * <ul>
 *   <li>从 {@code tasks} 反查 {@code session_id/user_id/agent_id}（不采信回调自报）；</li>
 *   <li>推导 {@code stream_id}：有会话为 {@code session:{id}}，否则 {@code task:{id}}；</li>
 *   <li>在<b>调用方事务内</b>用 {@code task_event_streams} 行锁分配 per-stream 单调
 *       {@code stream_seq}（{@code SELECT ... FOR UPDATE}，首行竞态用 INSERT + 重读兜底）；</li>
 *   <li>{@code event_id} 幂等：有稳定语义键时按
 *       {@code evt-<sha256(producer|event_type|semantic_key) 前 32hex>} 生成；重复键
 *       捕获 {@link DuplicateKeyException} 后读回已有行并按成功返回，<b>不回滚业务事务</b>。</li>
 * </ul>
 *
 * <p><b>边界</b>：本类不做业务表写回、不读事件（读归 WB-3c 投影/导出）；旧 INSERT 的
 * 5 列语义完全保留，新增列只是 envelope。{@code event_id} 允许为 NULL 的场景是
 * “可重复发生且无稳定 occurrence 键”的运营事件（queued/report_rejected/mandate_* 等），
 * 此时只保证 stream/seq，幂等由业务侧（callback_dedup / 扫描器）负责。</p>
 */
@Component
public class EventStore {

    private static final Logger log = LoggerFactory.getLogger(EventStore.class);

    /** 单条 INSERT：既有 5 列 + canonical envelope 9 列（schema_version 固定由代码写 1）。 */
    private static final String INSERT_SQL =
            "INSERT INTO task_events (task_id, run_id, event_type, payload, actor,"
                    + " event_id, stream_id, stream_seq, session_id, user_id, agent_id,"
                    + " correlation_id, schema_version, occurred_at)"
                    + " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)";

    private static final String SELECT_STREAM_SEQ =
            "SELECT next_seq FROM task_event_streams WHERE stream_id = ? FOR UPDATE";

    private static final String INSERT_STREAM =
            "INSERT INTO task_event_streams (stream_id, next_seq) VALUES (?, 1)";

    private static final String UPDATE_STREAM =
            "UPDATE task_event_streams SET next_seq = ? WHERE stream_id = ?";

    private static final String SELECT_EXISTING_BY_EVENT_ID =
            "SELECT event_id, stream_id, stream_seq FROM task_events WHERE event_id = ?";

    private final JdbcTemplate jdbcTemplate;

    /**
     * 逻辑回滚开关（WB-3a §1.4）：false 时只写旧 5 列（event_type/run_id/payload/actor/
     * task_id），不分配 stream/seq、不写 event_id。扫描器与旧读路径完全不受影响；
     * canonical 读/导出看不到关闭期间的事件。默认 true。
     *
     * <p>字段注入而非构造参数：单测直接 {@code new EventStore(jdbc)} 时保持默认 true。</p>
     */
    @Value("${verbot.eventlog.write.envelope:true}")
    private boolean envelopeEnabled = true;

    /** 旧 5 列 INSERT（逻辑回滚用；与 WB-3b 之前的写行为一致）。 */
    private static final String LEGACY_INSERT_SQL =
            "INSERT INTO task_events (task_id, run_id, event_type, payload, actor)"
                    + " VALUES (?, ?, ?, ?, ?)";

    public EventStore(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** canonical envelope 是否启用（ingest 端点在关闭时应拒绝，而非写半套行）。 */
    public boolean isEnvelopeEnabled() {
        return envelopeEnabled;
    }

    /** 任务事件归属（Java 反查真源）。 */
    public record TaskScope(Long taskId, String sessionId, Long userId, Long agentId) {

        /** stream_id：有会话归会话流，否则退化到任务流（legacy 任务 session_id 为空）。 */
        public String streamId() {
            return sessionId != null && !sessionId.isBlank()
                    ? "session:" + sessionId
                    : "task:" + taskId;
        }
    }

    /** 业务侧（同事务）事件写入指令。 */
    public record BusinessEvent(Long taskId, String runId, String eventType, String payloadJson,
                                String actor, String correlationId, String semanticKey,
                                LocalDateTime occurredAt) {
    }

    /** ingest/业务事件统一写入指令（scope 由调用方预先解析，批量时按 task 缓存）。 */
    public record AppendCommand(TaskScope scope, String producer, String eventType, String payloadJson,
                                String actor, String runId, String correlationId,
                                String eventId, String semanticKey, LocalDateTime occurredAt) {
    }

    /** 写入结果：duplicate=true 表示 event_id 命中已有行（返回已有 seq，不新增行）。 */
    public record AppendResult(String eventId, String streamId, long streamSeq, boolean duplicate) {
    }

    /**
     * 按 task_id 反查归属；任务不存在返回 {@code null}（ingest 据此 400，业务路径据此降级）。
     */
    public TaskScope resolveTaskScope(Long taskId) {
        if (taskId == null) {
            return null;
        }
        return jdbcTemplate.query(
                "SELECT id, session_id, user_id, agent_id FROM tasks WHERE id = ?",
                rs -> rs.next()
                        ? new TaskScope(rs.getLong("id"),
                        rs.getString("session_id"),
                        rs.getObject("user_id") == null ? null : rs.getLong("user_id"),
                        rs.getObject("agent_id") == null ? null : rs.getLong("agent_id"))
                        : null,
                taskId);
    }

    /**
     * 业务写入同事务落 canonical 事件（TaskRunService/TaskMandateService/TaskDispatchLimiter/
     * CallbackServiceImpl/SessionMessageServiceImpl 共用）。
     *
     * <p>调用方必须已在事务内（这些服务方法均 {@code @Transactional} 或由事务模板包裹）；
     * 事件 INSERT 抛错会随业务事务一起回滚（关键事件 fail-closed）。</p>
     */
    public AppendResult appendBusinessEvent(BusinessEvent event) {
        TaskScope scope = resolveTaskScope(event.taskId());
        if (scope == null) {
            // 防御：业务路径理论上任务一定存在；单测 mock 下也允许降级为任务流
            scope = new TaskScope(event.taskId(), null, null, null);
        }
        return append(new AppendCommand(scope, EventRegistry.Producer.JAVA.code(), event.eventType(),
                event.payloadJson(), event.actor(), event.runId(), event.correlationId(),
                null, event.semanticKey(), event.occurredAt()));
    }

    /**
     * 写入一条 canonical 事件（必须在事务内调用；{@code stream_seq} 行锁持有到事务提交）。
     *
     * @throws org.springframework.dao.DuplicateKeyException 仅当 event_id 重复但读不回已有行
     */
    public AppendResult append(AppendCommand cmd) {
        String streamId = cmd.scope().streamId();
        if (!envelopeEnabled) {
            // 逻辑回滚：旧 writer 行为（不改 scanner 依赖的 event_type/id 语义）
            jdbcTemplate.update(LEGACY_INSERT_SQL, cmd.scope().taskId(), normalizeRunId(cmd.runId()),
                    cmd.eventType(), cmd.payloadJson(), cmd.actor());
            return new AppendResult(null, null, 0L, false);
        }
        String eventId = cmd.eventId();
        if (eventId == null && cmd.semanticKey() != null && !cmd.semanticKey().isBlank()) {
            eventId = computeEventId(cmd.producer(), cmd.eventType(), cmd.semanticKey());
        }
        long seq = nextSeq(streamId);
        try {
            jdbcTemplate.update(INSERT_SQL,
                    cmd.scope().taskId(),
                    normalizeRunId(cmd.runId()),
                    cmd.eventType(),
                    cmd.payloadJson(),
                    cmd.actor(),
                    eventId,
                    streamId,
                    seq,
                    cmd.scope().sessionId(),
                    cmd.scope().userId(),
                    cmd.scope().agentId(),
                    cmd.correlationId(),
                    EventRegistry.SCHEMA_VERSION,
                    cmd.occurredAt() == null ? null : Timestamp.valueOf(cmd.occurredAt()));
            return new AppendResult(eventId, streamId, seq, false);
        } catch (DuplicateKeyException ex) {
            AppendResult existing = findByEventId(eventId);
            if (existing == null) {
                // 不是 event_id 冲突（可能是 stream 唯一键/其它约束）：交给调用方回滚
                throw ex;
            }
            // 生产方重试同一逻辑事件：只落一行，返回已有坐标；不得回滚业务事务
            log.info("事件重复投递已吸收：event_id={} stream_id={} seq={}",
                    eventId, existing.streamId(), existing.streamSeq());
            return existing;
        }
    }

    /** 分配 per-stream 单调 seq（行锁；首行竞态用 INSERT + 重读兜底）。 */
    private long nextSeq(String streamId) {
        Long current = jdbcTemplate.query(SELECT_STREAM_SEQ,
                rs -> rs.next() ? rs.getLong(1) : null, streamId);
        if (current == null) {
            try {
                jdbcTemplate.update(INSERT_STREAM, streamId);
                return 1L;
            } catch (DuplicateKeyException ex) {
                // 并发首写：另一事务已插入计数器行，重读后按常规分配
                current = jdbcTemplate.query(SELECT_STREAM_SEQ,
                        rs -> rs.next() ? rs.getLong(1) : null, streamId);
                if (current == null) {
                    throw ex;
                }
            }
        }
        long next = current + 1;
        jdbcTemplate.update(UPDATE_STREAM, next, streamId);
        return next;
    }

    /** 读回 event_id 已有行；不存在或 eventId 为 null 返回 {@code null}。 */
    private AppendResult findByEventId(String eventId) {
        if (eventId == null) {
            return null;
        }
        return jdbcTemplate.query(SELECT_EXISTING_BY_EVENT_ID,
                rs -> rs.next()
                        ? new AppendResult(rs.getString("event_id"),
                        rs.getString("stream_id"), rs.getLong("stream_seq"), true)
                        : null,
                eventId);
    }

    /**
     * {@code evt-} + sha256(producer|event_type|semantic_key) 前 32 hex（36 字符）。
     *
     * <p>哈希输入使用<b>实际落库的 event_type</b>；{@code stream_id} 不参与，避免
     * 生产者/Java 对 stream 推导不一致造成重复。semantic_key 必须跨重试稳定。</p>
     */
    public static String computeEventId(String producer, String eventType, String semanticKey) {
        String input = producer + "|" + eventType + "|" + semanticKey;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            String hex = HexFormat.of().formatHex(digest.digest(input.getBytes(StandardCharsets.UTF_8)));
            return "evt-" + hex.substring(0, 32);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    /** {@code task_events.run_id} 为 CHAR(36)：超长不截断冒充，按 NULL 落库（与既有回调一致）。 */
    private static String normalizeRunId(String runId) {
        if (runId == null || runId.isBlank()) {
            return null;
        }
        String trimmed = runId.trim();
        return trimmed.length() <= 36 ? trimmed : null;
    }
}