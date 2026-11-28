package com.verbot.autonomy.event;

import com.verbot.event.service.EventRegistry;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.sql.Timestamp;
import java.time.LocalDateTime;

/**
 * Autonomy 审计事件写入器（K-EVENT）：goal/inbox/outbox 三类自治事件只落
 * {@code agent_events}。
 *
 * <p><b>为什么独立</b>：K-J1/J2 曾把自治事件写入 {@code task_events} 的哨兵 {@code task_id=0}，
 * 所有用户共享 {@code stream:task:0}，既无用户隔离也无任务归属。本类改用按 {@code user_id}
 * 隔离的 {@code agent_events}，<b>没有 task_id 概念</b>，也不再触碰 canonical task 流。</p>
 *
 * <p><b>同事务</b>：只做一条 INSERT（加一次语义键读旧行），不开启/提交事务；由调用方
 * {@code @Transactional} 方法携带。写入失败（未登记事件名、payload 过长、DB 错误）直接抛出，
 * 随业务事务回滚（审计事件 fail-closed）。</p>
 *
 * <p><b>幂等</b>：{@code semantic_key} 非空时，<b>同用户</b>同 {@code (event_type, semantic_key)}
 * 已存在则
 * 吸收（返回 {@code false} 且不新增行）；与 WB-3b {@code EventStore} 的
 * {@code evt-<sha256(producer|event_type|semantic_key)>} 幂等口径一致。卡只定义三个普通索引，
 * 故不建唯一键；并发首写的极端竞态下可能多一行同类事件（可重复发生的运营事件本身也允许）。</p>
 *
 * <p><b>payload 边界</b>：只接受短 JSON（≤ {@value #MAX_PAYLOAD_CHARS} 字符），内容只允许
 * id/枚举/版本/计数/短码；正文留在 {@code agent_inbox.payload_json}/{@code agent_outbox.body}。</p>
 */
@Component
public class AgentEventStore {

    private static final Logger log = LoggerFactory.getLogger(AgentEventStore.class);

    /** 单条 INSERT（created_at 由调用方传入，便于同事务内多事件共享时钟）。 */
    private static final String INSERT_SQL =
            "INSERT INTO agent_events (user_id, event_type, goal_id, inbox_id, outbox_id,"
                    + " payload_json, semantic_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)";

    /** 语义键幂等探测（按用户隔离；event_type 前缀可用 idx_agent_events_type_created）。 */
    private static final String SELECT_BY_SEMANTIC_KEY =
            "SELECT 1 FROM agent_events WHERE user_id = ? AND event_type = ?"
                    + " AND semantic_key = ? LIMIT 1";

    /** payload 上限：审计载荷只含短字段；超长视为实现错误（fail-closed）。 */
    public static final int MAX_PAYLOAD_CHARS = 2048;

    /** 语义键上限（VARCHAR(191)）：canonical 模板生成键远短于此。 */
    public static final int MAX_SEMANTIC_KEY_CHARS = 191;

    private final JdbcTemplate jdbcTemplate;

    public AgentEventStore(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 写一条 Autonomy 审计事件（必须在调用方事务内）。
     *
     * @param userId      归属用户（必填 ≥1，隔离维度）
     * @param eventType   canonical 事件名（必须已登记 {@link EventRegistry#isKnown}）
     * @param payloadJson 短 JSON 载荷（允许 {@code null}；≤ {@value #MAX_PAYLOAD_CHARS} 字符）
     * @param semanticKey 稳定语义键（允许 {@code null}；非空时同键重复投递被吸收）
     * @param goalId      关联目标（可空；非空须 ≥1）
     * @param inboxId     关联收件箱行（可空；非空须 ≥1）
     * @param outboxId    关联投递行（可空；非空须 ≥1）
     * @return {@code true}=新增一行；{@code false}=同语义键已存在被吸收（未新增）
     * @throws IllegalArgumentException 参数非法或事件名未登记（调用方事务应回滚）
     */
    public boolean append(long userId, String eventType, String payloadJson, String semanticKey,
                          Long goalId, Long inboxId, Long outboxId) {
        if (userId < 1) {
            throw new IllegalArgumentException("agent_events.user_id 非法：" + userId);
        }
        if (!EventRegistry.isKnown(eventType)) {
            throw new IllegalArgumentException("未登记的 canonical 事件名：" + eventType);
        }
        if (payloadJson != null && payloadJson.length() > MAX_PAYLOAD_CHARS) {
            throw new IllegalArgumentException(
                    "agent_events.payload_json 超长（>" + MAX_PAYLOAD_CHARS + " 字符）");
        }
        String key = semanticKey == null || semanticKey.isBlank() ? null : semanticKey.trim();
        if (key != null && key.length() > MAX_SEMANTIC_KEY_CHARS) {
            throw new IllegalArgumentException(
                    "agent_events.semantic_key 超长（>" + MAX_SEMANTIC_KEY_CHARS + " 字符）");
        }
        requirePositiveOrNull(goalId, "goal_id");
        requirePositiveOrNull(inboxId, "inbox_id");
        requirePositiveOrNull(outboxId, "outbox_id");

        if (key != null && exists(userId, eventType, key)) {
            log.debug("自治审计事件已存在，按语义键吸收：user_id={} type={} key={}",
                    userId, eventType, key);
            return false;
        }
        jdbcTemplate.update(INSERT_SQL, userId, eventType, goalId, inboxId, outboxId,
                payloadJson, key, Timestamp.valueOf(LocalDateTime.now()));
        return true;
    }

    private boolean exists(long userId, String eventType, String semanticKey) {
        return Boolean.TRUE.equals(jdbcTemplate.query(SELECT_BY_SEMANTIC_KEY,
                rs -> rs.next() ? Boolean.TRUE : Boolean.FALSE, userId, eventType, semanticKey));
    }

    private static void requirePositiveOrNull(Long value, String field) {
        if (value != null && value < 1) {
            throw new IllegalArgumentException("agent_events." + field + " 非法：" + value);
        }
    }
}