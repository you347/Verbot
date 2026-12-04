package com.verbot.task.service;

import com.verbot.event.service.EventStore;

import jakarta.annotation.PostConstruct;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

import java.net.InetAddress;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * 任务派发并发槽（P5/V5；P5/B10 改为多实例 DB 行级许可）。
 *
 * <p><b>为什么改</b>：原实现用进程内 {@code Semaphore} 与 {@code acquired} map，多 Java 实例下
 * 上限被放大为「实例数 × 配置值」；且跨实例 stop 只能改 DB，持槽实例的内存许可不会释放，
 * 槽一直滞留到重启。现在许可真源是 {@code task_slots} 行：</p>
 * <ul>
 *   <li><b>占槽</b>：事务内先锁 {@code task_slot_scopes(global)} 行串行化跨实例计数，
 *       再 {@code INSERT}（{@code task_id} 主键，重复即已持有）+ {@code COUNT} 校验全局/单用户
 *       上限；超限抛异常回滚，调用方按「无槽」排队；</li>
 *   <li><b>释放</b>：{@code DELETE WHERE task_id=?}，affectedRows=0 即 no-op；不校验 instance_id，
 *       因此任一实例 stop/收口 run 都能释放持有者的槽（幂等，不会放大许可）；</li>
 *   <li><b>isHeld</b>：以 DB 行为准（不再看本进程内存），避免多实例下
 *       {@code acquiredHere} 误判导致失败路径误释放别的实例的槽；</li>
 *   <li><b>崩溃回收</b>：每个实例定期刷新自己行的 {@code heartbeat_at}；任一实例按 TTL 回收
 *       心跳过期且无 {@code pending/running} run 的孤儿行，并写 {@code task_events(slot_reclaimed)}。
 *       TTL 未到不回收；run 仍 active 时不回收（run 仍在真实占用并发，仅 Java 持有者失联）。</li>
 * </ul>
 *
 * <p><b>supervisor 槽位口径</b>（P5/B1，保持不变）：编排只由父任务占 1 槽，子任务 run 不占槽；
 * 子 run 结束时 {@code markEnded} 的 {@code release} 对未持槽 taskId 是幂等 no-op。</p>
 *
 * <p><b>启动回填</b>：{@link #rebuildFromActiveRuns()} 按
 * {@code task_runs state IN ('pending','running') AND tasks.parent_task_id IS NULL}
 * 且「任务没有子任务」{@code INSERT IGNORE} 回填 {@code task_slots}，幂等且只统计顶层任务；
 * 团队父任务（有子任务）的父 run 只承载心跳，不占槽。已有行保留原持有实例。</p>
 *
 * <p><b>事务边界</b>：占槽/释放/回收都用 {@code REQUIRES_NEW} 独立事务——调用方事务回滚
 * 不应撤销许可写入（B1 的「失败需显式归还新占槽」语义），释放也必须在调用方事务已标记
 * 回滚时仍然提交。计数的串行化锚点见 {@code task_slot_scopes}。</p>
 */
@Component
public class TaskDispatchLimiter {

    private static final Logger log = LoggerFactory.getLogger(TaskDispatchLimiter.class);

    /** 单轮 TTL 回收最多处理的行数，避免积压时一轮过长。 */
    private static final int MAX_RECLAIM_BATCH = 200;

    /** scope 锚点键：当前只有全局一个串行化作用域。 */
    private static final String GLOBAL_SCOPE = "global";

    private static final int DEFAULT_SLOT_TTL_SECONDS = 120;

    private static final int INSTANCE_ID_MAX_LENGTH = 64;

    private final JdbcTemplate jdbcTemplate;

    /** 全局并发上限（所有用户合计）。 */
    private final int maxConcurrent;

    /** 单用户并发上限。 */
    private final int maxConcurrentPerUser;

    /** 本实例标识：心跳只刷新自己的行；回填/回收事件里用于审计。 */
    private final String instanceId;

    /** 孤儿槽 TTL（秒）：心跳早于该阈值且无 active run 才允许回收。 */
    private final int slotTtlSeconds;

    /** 许可写入事务（REQUIRES_NEW）：不受调用方事务回滚影响。 */
    private final TransactionTemplate writeTx;

    /** 只读事务（REQUIRES_NEW）：避免调用方旧快照看不到其它实例刚提交的槽行。 */
    private final TransactionTemplate readTx;

    /** canonical 事件写入（WB-3b）：slot_reclaimed 与 DELETE 同一事务。 */
    private final EventStore eventStore;

    @Autowired
    public TaskDispatchLimiter(JdbcTemplate jdbcTemplate,
                               PlatformTransactionManager transactionManager,
                               @Value("${verbot.task.max-concurrent-runs:12}") int maxConcurrent,
                               @Value("${verbot.task.max-concurrent-runs-per-user:3}")
                               int maxConcurrentPerUser,
                               @Value("${verbot.task.instance-id:}") String instanceId,
                               @Value("${verbot.task.slot-ttl-seconds:120}") int slotTtlSeconds,
                               EventStore eventStore) {
        this.jdbcTemplate = jdbcTemplate;
        this.maxConcurrent = Math.max(1, maxConcurrent);
        this.maxConcurrentPerUser = Math.max(1, maxConcurrentPerUser);
        this.instanceId = normalizeInstanceId(instanceId);
        this.slotTtlSeconds = Math.max(2, slotTtlSeconds);
        this.writeTx = new TransactionTemplate(transactionManager);
        this.writeTx.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
        this.readTx = new TransactionTemplate(transactionManager);
        this.readTx.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
        this.readTx.setReadOnly(true);
        this.eventStore = eventStore;
    }

    /** 测试/手工装配用：从 JdbcTemplate 的 DataSource 建事务管理器，使用随机实例 ID。 */
    public TaskDispatchLimiter(JdbcTemplate jdbcTemplate, int maxConcurrent, int maxConcurrentPerUser) {
        this(jdbcTemplate, maxConcurrent, maxConcurrentPerUser, null, DEFAULT_SLOT_TTL_SECONDS);
    }

    /** 测试/手工装配用：可指定 instanceId 与 TTL，模拟多实例与心跳过期。 */
    public TaskDispatchLimiter(JdbcTemplate jdbcTemplate, int maxConcurrent, int maxConcurrentPerUser,
                               String instanceId, int slotTtlSeconds) {
        this(jdbcTemplate,
                new org.springframework.jdbc.datasource.DataSourceTransactionManager(
                        java.util.Objects.requireNonNull(jdbcTemplate.getDataSource(),
                                "TaskDispatchLimiter 需要绑定 DataSource 的 JdbcTemplate")),
                maxConcurrent, maxConcurrentPerUser, instanceId, slotTtlSeconds,
                new EventStore(jdbcTemplate));
    }

    /**
     * 非阻塞申请一个槽（DB 行级）：
     * <ol>
     *   <li>锁 {@code task_slot_scopes(global)} 行，串行化跨实例的入槽/计数；</li>
     *   <li>{@code INSERT task_slots}，主键冲突视为已持有（同一 task 重复申请幂等）；</li>
     *   <li>{@code COUNT} 全局/单用户；超限回滚本次 INSERT 并返回 {@code false}。</li>
     * </ol>
     *
     * @return true=已持有（含本次新占与原本已占）；false=达到上限或 DB 不可用
     */
    public boolean tryAcquire(long taskId, long userId) {
        if (taskId <= 0 || userId <= 0) {
            log.warn("并发槽申请参数非法：task_id={} user_id={}", taskId, userId);
            return false;
        }
        try {
            Boolean acquired = writeTx.execute(status -> {
                List<String> scope = jdbcTemplate.queryForList(
                        "SELECT scope_key FROM task_slot_scopes WHERE scope_key = ? FOR UPDATE",
                        String.class, GLOBAL_SCOPE);
                if (scope.isEmpty()) {
                    throw new IllegalStateException("task_slot_scopes 缺少 global 锚点（请先应用 B10 迁移）");
                }
                try {
                    jdbcTemplate.update(
                            "INSERT INTO task_slots (task_id, user_id, instance_id, acquired_at, heartbeat_at)"
                                    + " VALUES (?, ?, ?, NOW(), NOW())",
                            taskId, userId, instanceId);
                } catch (DuplicateKeyException alreadyHeld) {
                    // 同一 task 重复申请（retry -> dispatch 会二次申请）：已持有即成功
                    return true;
                }
                int globalUsed = count("SELECT COUNT(*) FROM task_slots");
                int userUsed = count("SELECT COUNT(*) FROM task_slots WHERE user_id = ?", userId);
                if (globalUsed > maxConcurrent || userUsed > maxConcurrentPerUser) {
                    throw new SlotLimitExceededException(globalUsed, userUsed);
                }
                log.debug("占槽成功：task_id={} user_id={} instance={} global={}/{} user={}/{}",
                        taskId, userId, instanceId, globalUsed, maxConcurrent, userUsed, maxConcurrentPerUser);
                return true;
            });
            return Boolean.TRUE.equals(acquired);
        } catch (SlotLimitExceededException ex) {
            log.info("并发执行已满：task_id={} user_id={} global={}/{} user={}/{}",
                    taskId, userId, ex.globalUsed, maxConcurrent, ex.userUsed, maxConcurrentPerUser);
            return false;
        } catch (RuntimeException ex) {
            // DB 不可用时按无槽处理（fail-closed）：宁可排队，也不能突破上限
            log.warn("并发槽申请失败（按无槽处理）：task_id={} user_id={}", taskId, userId, ex);
            return false;
        }
    }

    /**
     * 该任务当前是否持槽（DB 为准）。
     *
     * <p>用于区分「本次新占」与「早已持有」：补偿路径只能归还在本次调用中新占的槽。
     * 多实例下必须查 DB——本进程的内存状态看不到别的实例持有的槽。</p>
     */
    public boolean isHeld(long taskId) {
        try {
            Boolean held = readTx.execute(status ->
                    count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId) > 0);
            return Boolean.TRUE.equals(held);
        } catch (RuntimeException ex) {
            log.warn("查询并发槽失败（按未持槽处理）：task_id={}", taskId, ex);
            return false;
        }
    }

    /**
     * 释放槽（幂等，可跨实例）：{@code DELETE WHERE task_id=?}，0 行即 no-op。
     *
     * <p>不校验 instance_id：实例 B 上 stop 实例 A 持有的任务时，必须能删掉 A 的行，
     * 否则许可会滞留到 A 重启/心跳过期。失败只记 ERROR，由 TTL 回收兜底，不打断
     * 调用方的 run 收口/删除主流程。</p>
     */
    public void release(long taskId) {
        try {
            Integer deleted = writeTx.execute(status -> jdbcTemplate.update(
                    "DELETE FROM task_slots WHERE task_id = ?", taskId));
            if (deleted != null && deleted > 0) {
                log.info("释放并发槽：task_id={} by_instance={}", taskId, instanceId);
            }
        } catch (RuntimeException ex) {
            log.error("释放并发槽失败（等待 TTL 回收兜底）：task_id={}", taskId, ex);
        }
    }

    /**
     * 启动时按 DB 中的 active run 幂等回填槽行，避免重启后把已占用的槽当空闲。
     *
     * <p>只统计顶层任务（{@code parent_task_id IS NULL}）且<b>没有子任务</b>，
     * 与 B1「父占 1 槽、子 run 不占」口径一致；R-10J 起团队父任务也有一条不占槽的父 run
     * 承载心跳，必须排除「有子任务的父任务」，否则重启回填会给它多补一个槽。
     * 已有行保留原持有实例（{@code INSERT IGNORE}），不抢占别的实例的租约。
     * 回填与占槽共用 scope 锁，避免回填插行插进别人 INSERT+COUNT 的窗口里。</p>
     */
    @PostConstruct
    public void rebuildFromActiveRuns() {
        try {
            jdbcTemplate.update(
                    "INSERT IGNORE INTO task_slot_scopes (scope_key) VALUES (?)", GLOBAL_SCOPE);
            Integer inserted = writeTx.execute(status -> {
                jdbcTemplate.queryForList(
                        "SELECT scope_key FROM task_slot_scopes WHERE scope_key = ? FOR UPDATE",
                        String.class, GLOBAL_SCOPE);
                return jdbcTemplate.update(
                        "INSERT IGNORE INTO task_slots"
                                + " (task_id, user_id, instance_id, acquired_at, heartbeat_at)"
                                + " SELECT r.task_id, t.user_id, ?, NOW(), NOW()"
                                + " FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                                + " WHERE r.state IN ('pending','running')"
                                + "   AND t.parent_task_id IS NULL"
                                + "   AND t.status <> 'paused'"
                                // R-10J：有子任务的父任务（团队/编排父）不占并发槽
                                + "   AND NOT EXISTS (SELECT 1 FROM tasks c"
                                + "                   WHERE c.parent_task_id = t.id"
                                + "                     AND c.is_deleted = 0)",
                        instanceId);
            });
            int total = count("SELECT COUNT(*) FROM task_slots");
            log.info("并发槽回填：新增 {} 条，当前持槽 {} 条，instance={}",
                    inserted == null ? 0 : inserted, total, instanceId);
        } catch (RuntimeException ex) {
            log.warn("并发槽回填失败（保持 DB 现状启动）：{}", ex.getMessage());
        }
    }

    /**
     * 刷新本实例持有槽的心跳（默认 15s 一次）。
     *
     * <p>只更新 {@code instance_id = 本实例} 的行；别的实例的行由它们自己续命。
     * 单条 UPDATE 自带提交，失败只 WARN（下一轮重试）。</p>
     */
    @Scheduled(fixedDelayString = "${verbot.task.slot-heartbeat-interval-ms:15000}")
    public void heartbeatOwnSlots() {
        try {
            int refreshed = jdbcTemplate.update(
                    "UPDATE task_slots SET heartbeat_at = NOW() WHERE instance_id = ?", instanceId);
            if (refreshed > 0) {
                log.debug("刷新并发槽心跳：instance={} rows={}", instanceId, refreshed);
            }
        } catch (RuntimeException ex) {
            log.warn("刷新并发槽心跳失败：instance={} {}", instanceId, ex.getMessage());
        }
    }

    /**
     * 回收心跳过期的孤儿槽（默认 30s 一次），并写 {@code task_events(slot_reclaimed)}。
     *
     * <p>双重保护：{@code heartbeat_at < NOW() - TTL} 才可回收；任务仍有
     * {@code pending/running} run 时不回收——run 仍真实占用并发，只是 Java 持有者失联。
     * 多实例同时扫描时，条件 DELETE 保证只有一行删除成功、事件只写一次。</p>
     */
    @Scheduled(fixedDelayString = "${verbot.task.slot-reaper-interval-ms:30000}")
    public void reclaimExpiredSlots() {
        List<Map<String, Object>> expired;
        try {
            expired = jdbcTemplate.queryForList(
                    "SELECT s.task_id, s.instance_id, s.heartbeat_at FROM task_slots s"
                            + " WHERE s.heartbeat_at < DATE_SUB(NOW(), INTERVAL ? SECOND)"
                            + "   AND NOT EXISTS (SELECT 1 FROM task_runs r"
                            + "                   WHERE r.task_id = s.task_id"
                            + "                     AND r.state IN ('pending','running'))"
                            + " ORDER BY s.heartbeat_at ASC LIMIT " + MAX_RECLAIM_BATCH,
                    slotTtlSeconds);
        } catch (RuntimeException ex) {
            log.warn("并发槽回收扫描失败：{}", ex.getMessage());
            return;
        }
        for (Map<String, Object> row : expired) {
            long taskId = ((Number) row.get("task_id")).longValue();
            String ownerInstance = String.valueOf(row.get("instance_id"));
            String heartbeatAt = String.valueOf(row.get("heartbeat_at"));
            try {
                Integer deleted = writeTx.execute(status -> {
                    int removed = jdbcTemplate.update(
                            "DELETE FROM task_slots WHERE task_id = ?"
                                    + "   AND heartbeat_at < DATE_SUB(NOW(), INTERVAL ? SECOND)"
                                    + "   AND NOT EXISTS (SELECT 1 FROM task_runs r"
                                    + "                   WHERE r.task_id = task_slots.task_id"
                                    + "                     AND r.state IN ('pending','running'))",
                            taskId, slotTtlSeconds);
                    if (removed > 0) {
                        eventStore.appendBusinessEvent(new EventStore.BusinessEvent(
                                taskId, null, "slot_reclaimed",
                                reclaimPayload(ownerInstance, heartbeatAt), "system",
                                null, null, java.time.LocalDateTime.now()));
                    }
                    return removed;
                });
                if (deleted != null && deleted > 0) {
                    log.warn("回收过期并发槽：task_id={} owner_instance={} heartbeat_at={} reclaimed_by={}",
                            taskId, ownerInstance, heartbeatAt, instanceId);
                }
            } catch (RuntimeException ex) {
                // 单条失败不影响本轮其它行；下一轮扫描会重试
                log.warn("回收过期并发槽失败，跳过：task_id={} {}", taskId, ex.getMessage());
            }
        }
    }

    /** 本实例标识（审计/诊断用）。 */
    public String getInstanceId() {
        return instanceId;
    }

    private static String normalizeInstanceId(String configured) {
        String value = configured == null ? "" : configured.trim();
        if (value.isEmpty()) {
            String host;
            try {
                host = InetAddress.getLocalHost().getHostName();
            } catch (Exception ex) {
                host = "unknown";
            }
            value = host + "-" + UUID.randomUUID().toString().substring(0, 8);
        }
        return value.length() <= INSTANCE_ID_MAX_LENGTH
                ? value : value.substring(0, INSTANCE_ID_MAX_LENGTH);
    }

    private String reclaimPayload(String ownerInstance, String heartbeatAt) {
        return "{\"reason\":\"heartbeat_ttl_expired\",\"owner_instance\":" + jsonText(ownerInstance)
                + ",\"heartbeat_at\":" + jsonText(heartbeatAt)
                + ",\"reclaimed_by\":" + jsonText(instanceId) + "}";
    }

    private static String jsonText(String value) {
        if (value == null) {
            return "null";
        }
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    private int count(String sql, Object... args) {
        Integer value = jdbcTemplate.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    /** 超过上限：抛出以触发事务回滚，外层捕获后按无槽返回。 */
    private static final class SlotLimitExceededException extends RuntimeException {

        private final int globalUsed;

        private final int userUsed;

        private SlotLimitExceededException(int globalUsed, int userUsed) {
            super("并发槽已满");
            this.globalUsed = globalUsed;
            this.userUsed = userUsed;
        }
    }
}