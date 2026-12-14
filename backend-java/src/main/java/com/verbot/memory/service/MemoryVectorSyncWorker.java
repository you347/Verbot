package com.verbot.memory.service;

import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 共享记忆向量同步 worker（CLC-R1 / R1-A，01 §4.4）。
 *
 * <p>扫描 {@code memory_vector_sync} 到期行，按 {@code global_memories} <b>当前</b>权威状态
 * 重新判定后再同步到 Python：</p>
 * <ul>
 *   <li>{@code upsert} 且当前 approved/未删/未过期 → 发送当前正文与当前版本；</li>
 *   <li>{@code upsert} 但当前已不可见 → 改发 {@code delete}；</li>
 *   <li>{@code delete} → 发送删除；</li>
 *   <li>{@code stale}（Python 已有更高版本）视为成功，避免旧任务覆盖新状态。</li>
 * </ul>
 *
 * <p>日志只记录 memory_id / action / version / attempts / error_code，<b>不记录正文</b>。</p>
 */
@Component
public class MemoryVectorSyncWorker {

    private static final Logger log = LoggerFactory.getLogger(MemoryVectorSyncWorker.class);

    /** 退避阶梯（秒）：2s / 8s / 30s / 2min / 10min，之后保持 10min。 */
    private static final long[] BACKOFF_SECONDS = {2L, 8L, 30L, 120L, 600L};

    private static final int MAX_ERROR_CODE_CHARS = 64;

    private final MemoryVectorSyncOutbox outbox;

    private final GlobalMemoryAuthorityRepository authorityRepository;

    private final MemoryVectorSyncClient client;

    @Value("${verbot.memory.vector-sync.enabled:true}")
    private boolean enabled = true;

    @Value("${verbot.memory.vector-sync.batch-size:20}")
    private int batchSize = 20;

    @Value("${verbot.memory.vector-sync.max-attempts:10}")
    private int maxAttempts = 10;

    public MemoryVectorSyncWorker(MemoryVectorSyncOutbox outbox,
                                  GlobalMemoryAuthorityRepository authorityRepository,
                                  MemoryVectorSyncClient client) {
        this.outbox = outbox;
        this.authorityRepository = authorityRepository;
        this.client = client;
    }

    @Scheduled(fixedDelayString = "${verbot.memory.vector-sync.interval-ms:2000}",
            initialDelayString = "${verbot.memory.vector-sync.initial-delay-ms:2000}")
    public void scheduledRun() {
        if (!enabled) {
            return;
        }
        try {
            processBatch();
        } catch (RuntimeException ex) {
            // 轮询级异常只告警：下一轮继续，不中断调度线程。
            log.warn("共享记忆向量同步扫描失败：error={}", ex.getClass().getSimpleName());
        }
    }

    /**
     * 处理一批到期行；返回本批处理条数（供测试与观测）。
     */
    public int processBatch() {
        List<MemoryVectorSyncJob> jobs = outbox.claimDue(Math.max(1, batchSize));
        int processed = 0;
        for (MemoryVectorSyncJob job : jobs) {
            process(job);
            processed++;
        }
        return processed;
    }

    private void process(MemoryVectorSyncJob job) {
        try {
            GlobalMemoryState state = authorityRepository.findState(job.userId(), job.memoryId())
                    .orElse(null);
            LocalDateTime now = authorityRepository.now();

            String action = job.action();
            String content = null;
            String category = null;
            int version = job.contentVersion();
            if (state != null) {
                version = Math.max(version, state.version());
            }
            if ("upsert".equals(action)) {
                boolean visible = state != null && state.isVisible(now);
                if (!visible) {
                    // 入箱后又被拒绝/删除/过期：改发删除，避免陈旧实体被重新灌入。
                    action = "delete";
                } else {
                    content = state.content();
                    category = state.category();
                }
            }

            MemoryVectorSyncResult result = client.sync(
                    job.userId(), job.memoryId(), action, version, content, category);
            outbox.markDone(job.id());
            log.info("共享记忆向量同步完成：memory_id={} action={} version={} attempts={} stale={}",
                    job.memoryId(), action, version, job.attempts(), result.stale());
        } catch (RuntimeException ex) {
            handleFailure(job, ex);
        }
    }

    private void handleFailure(MemoryVectorSyncJob job, RuntimeException ex) {
        String errorCode = errorCode(ex);
        if (job.attempts() >= Math.max(1, maxAttempts)) {
            outbox.markDead(job.id(), errorCode);
            log.error("共享记忆向量同步进入死信：memory_id={} action={} version={} attempts={} error_code={}",
                    job.memoryId(), job.action(), job.contentVersion(), job.attempts(), errorCode);
            return;
        }
        LocalDateTime nextAttemptAt = authorityRepository.now()
                .plusSeconds(backoffSeconds(job.attempts()));
        outbox.scheduleRetry(job.id(), nextAttemptAt, errorCode);
        log.warn("共享记忆向量同步失败，将重试：memory_id={} action={} version={} attempts={} error_code={}",
                job.memoryId(), job.action(), job.contentVersion(), job.attempts(), errorCode);
    }

    private static long backoffSeconds(int attempts) {
        int index = Math.min(Math.max(attempts, 1), BACKOFF_SECONDS.length) - 1;
        return BACKOFF_SECONDS[index];
    }

    private static String errorCode(RuntimeException ex) {
        String code = ex instanceof MemoryVectorSyncException syncException
                ? syncException.getErrorCode()
                : ex.getClass().getSimpleName().toLowerCase();
        return code.length() > MAX_ERROR_CODE_CHARS ? code.substring(0, MAX_ERROR_CODE_CHARS) : code;
    }
}
