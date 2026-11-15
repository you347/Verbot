package com.verbot.task.service;

import jakarta.annotation.PostConstruct;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;

/**
 * 任务派发并发槽（P5/V5，闭合「无 slot」）。
 *
 * <p>两层信号量：全局 {@code max-concurrent-runs}（跨用户总并发）与
 * per-user {@code max-concurrent-runs-per-user}（单用户并发）。派发前
 * {@link #tryAcquire(long, long)} 非阻塞占槽；run 进入终态时
 * {@link #release(long)} 归还。不使用线程阻塞等待，占不到槽就排队
 * （任务留在 {@code created}/{@code error}，写 {@code task_events(queued)}，
 * 由 {@code TaskDispatchQueueScanner} 每 5 秒补位）。</p>
 *
 * <p><b>与 {@code MAX_TASKS_PER_AGENT=8} 的关系</b>：那个常量约束的是
 * 「单 Agent 未终止顶层任务数」，不是并发数；本类只约束真正在跑的 run，
 * 两者语义互不替代、互不修改。</p>
 *
 * <p><b>supervisor 槽位口径</b>（P5/B1）：编排只由父任务占 1 槽，子任务 run 不占槽——
 * 与配额「只统计 {@code parent_task_id IS NULL} 的顶层任务」口径一致；子 run 结束时
 * {@code markEnded} 的 {@code release} 对未持槽 taskId 是幂等 no-op。</p>
 *
 * <p><b>重启重建</b>：{@link #rebuildFromActiveRuns()} 在启动时按
 * {@code task_runs state IN ('pending','running')} 计数初始化剩余许可，
 * 并把 active run 的 taskId 记入已持有表，后续 {@code markEnded} 仍能正确归还。
 * 重建同样只统计顶层任务的 run（子 run 不占槽，计入会凭空吃许可）。
 * 多 Java 实例部署时该内存态不共享，需要改用 DB 行锁或分布式信号量（本卡未做）。</p>
 */
@Component
public class TaskDispatchLimiter {

    private static final Logger log = LoggerFactory.getLogger(TaskDispatchLimiter.class);

    private final JdbcTemplate jdbcTemplate;

    /** 全局并发上限（所有用户合计）。 */
    private final int maxConcurrent;

    /** 单用户并发上限。 */
    private final int maxConcurrentPerUser;

    /** 全局信号量；重建时整体替换（启动阶段单线程写入）。 */
    private volatile Semaphore global;

    /** 每用户信号量；重建时整体替换，避免清空过程中的半初始化状态。 */
    private volatile ConcurrentHashMap<Long, Semaphore> perUser = new ConcurrentHashMap<>();

    /** 已占槽的任务：{@code taskId -> userId}；release 幂等性来源。 */
    private final ConcurrentHashMap<Long, Long> acquired = new ConcurrentHashMap<>();

    public TaskDispatchLimiter(JdbcTemplate jdbcTemplate,
                               @Value("${verbot.task.max-concurrent-runs:12}") int maxConcurrent,
                               @Value("${verbot.task.max-concurrent-runs-per-user:3}")
                               int maxConcurrentPerUser) {
        this.jdbcTemplate = jdbcTemplate;
        this.maxConcurrent = Math.max(1, maxConcurrent);
        this.maxConcurrentPerUser = Math.max(1, maxConcurrentPerUser);
        this.global = new Semaphore(this.maxConcurrent);
    }

    /**
     * 非阻塞申请一个槽：先全局、再 per-user；per-user 失败时归还全局。
     *
     * <p>同一 taskId 重复申请视为已持有（返回 {@code true} 且不重复计数）：
     * {@code retry} 先占槽、再进 {@code dispatchExecution} 会二次申请同一任务。</p>
     */
    public boolean tryAcquire(long taskId, long userId) {
        if (acquired.containsKey(taskId)) {
            return true;
        }
        Semaphore g = global;
        if (!g.tryAcquire()) {
            return false;
        }
        Semaphore userSemaphore = perUser.computeIfAbsent(userId, id -> new Semaphore(maxConcurrentPerUser));
        if (!userSemaphore.tryAcquire()) {
            g.release();
            return false;
        }
        Long previous = acquired.putIfAbsent(taskId, userId);
        if (previous != null) {
            // 并发重复申请同一任务：本次多占的许可立即归还，视为已持有
            userSemaphore.release();
            g.release();
        }
        return true;
    }

    /**
     * 该任务当前是否已持槽。
     *
     * <p>用于区分「本次新占」与「早已持有」：补偿路径只能归还在本次调用中新占的槽，
     * 否则会把别的 active run 的许可一起释放（P5/B1）。</p>
     */
    public boolean isHeld(long taskId) {
        return acquired.containsKey(taskId);
    }

    /**
     * 释放槽（幂等）：按 {@code taskId -> userId} 记录归还 per-user 与全局许可；
     * 未知 taskId（已释放/从未占用）直接 no-op。
     */
    public void release(long taskId) {
        Long userId = acquired.remove(taskId);
        if (userId == null) {
            return;
        }
        Semaphore userSemaphore = perUser.get(userId);
        if (userSemaphore != null) {
            userSemaphore.release();
        }
        global.release();
        log.debug("释放并发槽：task_id={} user_id={}", taskId, userId);
    }

    /**
     * 启动时按 DB 中的 active run 重建许可，避免 Java 重启后把已经占用的槽当成空闲。
     *
     * <p>许可数 = {@code max(0, 上限 - active 数)}；active 超过上限时为 0。
     * 查询失败只 WARN 并按空队列启动：宁可短暂放宽，也不能让服务起不来。</p>
     */
    @PostConstruct
    public void rebuildFromActiveRuns() {
        List<Map<String, Object>> rows;
        try {
            rows = jdbcTemplate.queryForList(
                    "SELECT r.task_id, t.user_id FROM task_runs r"
                            + " JOIN tasks t ON t.id = r.task_id"
                            + " WHERE r.state IN ('pending','running')"
                            + "   AND t.parent_task_id IS NULL");
        } catch (RuntimeException ex) {
            log.warn("并发槽重建失败（按空队列启动）：{}", ex.getMessage());
            return;
        }

        Map<Long, Integer> activePerUser = new HashMap<>();
        Map<Long, Long> ownerByTask = new HashMap<>();
        for (Map<String, Object> row : rows) {
            long taskId = ((Number) row.get("task_id")).longValue();
            long userId = ((Number) row.get("user_id")).longValue();
            ownerByTask.put(taskId, userId);
            activePerUser.merge(userId, 1, Integer::sum);
        }

        ConcurrentHashMap<Long, Semaphore> rebuiltUser = new ConcurrentHashMap<>();
        activePerUser.forEach((userId, count) -> rebuiltUser.put(
                userId, new Semaphore(Math.max(0, maxConcurrentPerUser - count))));

        acquired.clear();
        acquired.putAll(ownerByTask);
        perUser = rebuiltUser;
        global = new Semaphore(Math.max(0, maxConcurrent - rows.size()));
        log.info("并发槽重建：active_run={} 全局可用={} 涉及用户={}",
                rows.size(), Math.max(0, maxConcurrent - rows.size()), activePerUser.size());
    }
}
