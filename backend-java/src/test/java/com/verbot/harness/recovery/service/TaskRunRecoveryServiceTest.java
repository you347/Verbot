package com.verbot.harness.recovery.service;

import com.verbot.harness.recovery.dto.RecoveryCreateResult;
import com.verbot.harness.recovery.entity.TaskRunRecovery;
import com.verbot.harness.recovery.mapper.TaskRunRecoveryMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.dao.DuplicateKeyException;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link TaskRunRecoveryService} 单元测试（H3-01）：不依赖 DB。
 *
 * <p>钉住：幂等 create（含唯一键竞争兜底与 run 对冲突）、claim 单赢家/幂等/非 owner/过期、
 * 非法迁移/终态回退/非 owner/过期租约/CAS 竞争、统计补零。真实 MySQL 原子性由
 * {@code TaskRunRecoveryRealDbTest} 覆盖。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class TaskRunRecoveryServiceTest {

    private static final long TASK_ID = 42L;

    private static final long USER_ID = 7L;

    private static final String SOURCE_RUN = "11111111-1111-4111-8111-111111111111";

    private static final String TARGET_RUN = "22222222-2222-4222-8222-222222222222";

    private static final String OTHER_TARGET_RUN = "33333333-3333-4333-8333-333333333333";

    private static final String RECOVERY_ID = "44444444-4444-4444-8444-444444444444";

    private static final String OWNER = "recovery-worker-a";

    private static final String OTHER_OWNER = "recovery-worker-b";

    private static final String REASON = "waiting_input";

    @Mock
    private TaskRunRecoveryMapper mapper;

    private TaskRunRecoveryService service;

    @BeforeEach
    void setUp() {
        service = new TaskRunRecoveryService(mapper);
    }

    // ==================================================================
    // 幂等 create
    // ==================================================================

    @Test
    @DisplayName("create：首次插入 pending/attempts=0，UUID 与 dedup_key 归一化")
    void create_newPendingRow() {
        when(mapper.selectByDedupKey(anyString())).thenReturn(null);
        when(mapper.insert(any(TaskRunRecovery.class))).thenReturn(1);

        RecoveryCreateResult result = service.create(TASK_ID, USER_ID,
                SOURCE_RUN.toUpperCase(), TARGET_RUN.toUpperCase(), "WAITING_INPUT");

        assertTrue(result.created());
        TaskRunRecovery row = result.recovery();
        assertEquals(RecoveryState.PENDING, row.getStatus());
        assertEquals(0, row.getAttempts());
        assertEquals(SOURCE_RUN, row.getSourceRunId(), "UUID 小写归一");
        assertEquals(TARGET_RUN, row.getTargetRunId());
        assertEquals(REASON, row.getReason(), "reason 小写归一");
        assertEquals(TaskRunRecoveryService.POLICY_WAITING_INPUT_REHANG, row.getPolicy(),
                "H3-01 既有调用默认 waiting_input_rehang");
        assertEquals(64, row.getDedupKey().length());
        assertEquals(row.getDedupKey().toLowerCase(), row.getDedupKey());
        UUID.fromString(row.getRecoveryId());
        verify(mapper).insert(any(TaskRunRecovery.class));
    }

    @Test
    @DisplayName("create：同 dedup_key 命中既有行 → created=false、不插入、不改写 target")
    void create_idempotentHit() {
        TaskRunRecovery existing = row(RecoveryState.PENDING, null, null);
        existing.setTargetRunId(OTHER_TARGET_RUN);
        when(mapper.selectByDedupKey(anyString())).thenReturn(existing);

        RecoveryCreateResult result = service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN,
                REASON);

        assertFalse(result.created());
        assertSame(existing, result.recovery());
        assertEquals(OTHER_TARGET_RUN, result.recovery().getTargetRunId(), "不改写首次 target");
        verify(mapper, never()).insert(any(TaskRunRecovery.class));
    }

    @Test
    @DisplayName("create：dedup 命中但 user 归属不一致 → RECOVERY_DEDUP_CONFLICT（串台防御）")
    void create_dedupOwnershipMismatch() {
        TaskRunRecovery existing = row(RecoveryState.PENDING, null, null);
        existing.setUserId(USER_ID + 1);
        when(mapper.selectByDedupKey(anyString())).thenReturn(existing);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, REASON));
        assertEquals(RecoveryException.DEDUP_CONFLICT, ex.getReasonCode());
        verify(mapper, never()).insert(any(TaskRunRecovery.class));
    }

    @Test
    @DisplayName("create：并发插入触发 dedup 唯一键 → 重读赢家并返回 created=false")
    void create_duplicateRaceReturnsWinner() {
        TaskRunRecovery winner = row(RecoveryState.PENDING, null, null);
        when(mapper.selectByDedupKey(anyString())).thenReturn(null, winner);
        when(mapper.insert(any(TaskRunRecovery.class)))
                .thenThrow(new DuplicateKeyException("dup dedup_key"));

        RecoveryCreateResult result = service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN,
                REASON);

        assertFalse(result.created());
        assertSame(winner, result.recovery());
    }

    @Test
    @DisplayName("create：同 source/target 已有不同 reason 的记录 → RECOVERY_RUN_PAIR_CONFLICT")
    void create_runPairConflict() {
        TaskRunRecovery pair = row(RecoveryState.PENDING, null, null);
        when(mapper.selectByDedupKey(anyString())).thenReturn(null);
        when(mapper.insert(any(TaskRunRecovery.class)))
                .thenThrow(new DuplicateKeyException("dup source_target"));
        when(mapper.selectBySourceAndTarget(SOURCE_RUN, TARGET_RUN)).thenReturn(pair);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, "clean_boundary"));
        assertEquals(RecoveryException.RUN_PAIR_CONFLICT, ex.getReasonCode());
    }

    @Test
    @DisplayName("create：source=target / 非 UUID / 非法 reason → 400 语义")
    void create_rejectsInvalidInput() {
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, SOURCE_RUN, REASON))
                .getReasonCode());
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, "not-a-uuid", TARGET_RUN, REASON))
                .getReasonCode());
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, "bad reason!"))
                .getReasonCode());
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(0L, USER_ID, SOURCE_RUN, TARGET_RUN, REASON))
                .getReasonCode());
        verify(mapper, never()).insert(any(TaskRunRecovery.class));
    }

    @Test
    @DisplayName("create：policy 白名单仅 waiting_input_rehang；显式策略小写归一")
    void create_policyWhitelist() {
        when(mapper.selectByDedupKey(anyString())).thenReturn(null);
        when(mapper.insert(any(TaskRunRecovery.class))).thenReturn(1);

        RecoveryCreateResult result = service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN,
                REASON, "WAITING_INPUT_REHANG");
        assertEquals(TaskRunRecoveryService.POLICY_WAITING_INPUT_REHANG,
                result.recovery().getPolicy());

        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, REASON,
                        "effect_resume"))
                .getReasonCode());
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, REASON,
                        "  "))
                .getReasonCode());
    }

    @Test
    @DisplayName("create：dedup 命中但 policy 不一致 → RECOVERY_DEDUP_CONFLICT")
    void create_policyMismatchConflict() {
        TaskRunRecovery existing = row(RecoveryState.PENDING, null, null);
        existing.setPolicy("effect_resume");
        when(mapper.selectByDedupKey(anyString())).thenReturn(existing);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN, REASON));
        assertEquals(RecoveryException.DEDUP_CONFLICT, ex.getReasonCode());
    }

    // ==================================================================
    // claim
    // ==================================================================

    @Test
    @DisplayName("claim：两 worker 并发抢同一 pending，恰好一个赢，另一个 NOT_CLAIMABLE")
    void claim_concurrentSingleWinner() throws Exception {
        TaskRunRecovery stored = row(RecoveryState.PENDING, null, null);
        Object lock = new Object();
        when(mapper.markClaimed(anyString(), anyString(), any(), any())).thenAnswer(invocation -> {
            synchronized (lock) {
                TaskRunRecovery current = stored;
                if (!RecoveryState.PENDING.equals(current.getStatus())) {
                    return 0;
                }
                current.setStatus(RecoveryState.CLAIMED);
                current.setClaimedBy(invocation.getArgument(1));
                current.setLeaseUntil(invocation.getArgument(2));
                current.setAttempts(current.getAttempts() + 1);
                return 1;
            }
        });
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenAnswer(invocation -> stored);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new java.util.ArrayList<>();
            for (String worker : List.of(OWNER, OTHER_OWNER)) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        service.claim(RECOVERY_ID, worker, 30);
                        return "ok:" + worker;
                    } catch (RecoveryException e) {
                        return "fail:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new java.util.ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            assertEquals(1, results.stream().filter(r -> r.startsWith("ok:")).count(),
                    "claim 必须只有一个赢家：" + results);
            assertEquals(List.of(RecoveryException.NOT_CLAIMABLE), results.stream()
                    .filter(r -> r.startsWith("fail:"))
                    .map(r -> r.substring("fail:".length())).toList());
            assertEquals(1, stored.getAttempts());
            assertTrue(RecoveryState.CLAIMED.equals(stored.getStatus()));
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("claim：同 owner 租约内重复 claim 幂等（不增 attempts）；不同 owner 拒绝")
    void claim_sameOwnerIdempotentDifferentOwnerRejected() {
        LocalDateTime future = LocalDateTime.now().plusSeconds(60);
        TaskRunRecovery claimed = row(RecoveryState.CLAIMED, OWNER, future);
        claimed.setAttempts(1);
        when(mapper.markClaimed(anyString(), anyString(), any(), any())).thenReturn(0);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(claimed);

        assertSame(claimed, service.claim(RECOVERY_ID, OWNER, 30));
        assertEquals(1, claimed.getAttempts(), "幂等命中不重复计数");

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.claim(RECOVERY_ID, OTHER_OWNER, 30));
        assertEquals(RecoveryException.NOT_CLAIMABLE, ex.getReasonCode());
    }

    @Test
    @DisplayName("claim：同 owner 但租约已过期 → NOT_CLAIMABLE（不允许直接续命）")
    void claim_expiredLeaseRejected() {
        TaskRunRecovery expired = row(RecoveryState.CLAIMED, OWNER,
                LocalDateTime.now().minusSeconds(5));
        when(mapper.markClaimed(anyString(), anyString(), any(), any())).thenReturn(0);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(expired);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.claim(RECOVERY_ID, OWNER, 30));
        assertEquals(RecoveryException.NOT_CLAIMABLE, ex.getReasonCode());
    }

    @Test
    @DisplayName("claim：不存在 → RECOVERY_NOT_FOUND")
    void claim_notFound() {
        when(mapper.markClaimed(anyString(), anyString(), any(), any())).thenReturn(0);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(null);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.claim(RECOVERY_ID, OWNER, 30));
        assertEquals(RecoveryException.NOT_FOUND, ex.getReasonCode());
    }

    // ==================================================================
    // 状态迁移
    // ==================================================================

    @Test
    @DisplayName("transition：claimed→dispatching 成功（续租、不落 last_error）")
    void transition_happyPath() {
        TaskRunRecovery current = row(RecoveryState.CLAIMED, OWNER,
                LocalDateTime.now().plusSeconds(30));
        TaskRunRecovery updated = row(RecoveryState.DISPATCHING, OWNER,
                LocalDateTime.now().plusSeconds(30));
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(current, updated);
        when(mapper.transition(eq(RECOVERY_ID), eq(RecoveryState.CLAIMED),
                eq(RecoveryState.DISPATCHING), eq(OWNER), eq(false), any(), isNull(), any()))
                .thenReturn(1);

        TaskRunRecovery result = service.transition(RECOVERY_ID, RecoveryState.DISPATCHING, OWNER);

        assertEquals(RecoveryState.DISPATCHING, result.getStatus());
        verify(mapper).transition(eq(RECOVERY_ID), eq(RecoveryState.CLAIMED),
                eq(RecoveryState.DISPATCHING), eq(OWNER), eq(false), any(), isNull(), any());
    }

    @Test
    @DisplayName("transition：pending→running / claimed→succeeded / pending→claimed 均非法")
    void transition_illegalJumpsRejected() {
        TaskRunRecovery pending = row(RecoveryState.PENDING, null, null);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(pending);

        assertEquals(RecoveryException.ILLEGAL_TRANSITION, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.RUNNING, OWNER))
                .getReasonCode());
        assertEquals(RecoveryException.ILLEGAL_TRANSITION, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.CLAIMED, OWNER))
                .getReasonCode());

        TaskRunRecovery claimed = row(RecoveryState.CLAIMED, OWNER,
                LocalDateTime.now().plusSeconds(30));
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(claimed);
        assertEquals(RecoveryException.ILLEGAL_TRANSITION, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.SUCCEEDED, OWNER))
                .getReasonCode());
        verify(mapper, never()).transition(anyString(), anyString(), anyString(), anyString(),
                anyBoolean(), any(), any(), any());
    }

    @Test
    @DisplayName("transition：pending 无 owner 可旁路 cancelled；failed 仍要求 last_error")
    void transition_pendingBypassWithoutOwner() {
        TaskRunRecovery pending = row(RecoveryState.PENDING, null, null);
        TaskRunRecovery cancelled = row(RecoveryState.CANCELLED, null, null);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(pending, cancelled);
        when(mapper.abandonPending(eq(RECOVERY_ID), eq(RecoveryState.CANCELLED),
                isNull(), any())).thenReturn(1);

        TaskRunRecovery result = service.transition(RECOVERY_ID, RecoveryState.CANCELLED, null);

        assertEquals(RecoveryState.CANCELLED, result.getStatus());
        verify(mapper).abandonPending(eq(RECOVERY_ID), eq(RecoveryState.CANCELLED),
                isNull(), any());

        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(pending);
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.FAILED, null))
                .getReasonCode());
    }

    @Test
    @DisplayName("transition：终态不可回退（succeeded→running 拒绝）；同终态重复上报幂等")
    void transition_terminalNoRollback() {
        TaskRunRecovery succeeded = row(RecoveryState.SUCCEEDED, OWNER, null);
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(succeeded);

        assertEquals(RecoveryException.ILLEGAL_TRANSITION, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.RUNNING, OWNER))
                .getReasonCode());
        assertEquals(RecoveryException.ILLEGAL_TRANSITION, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.CLAIMED, OWNER))
                .getReasonCode());
        assertSame(succeeded, service.transition(RECOVERY_ID, RecoveryState.SUCCEEDED, OWNER));
        verify(mapper, never()).transition(anyString(), anyString(), anyString(), anyString(),
                anyBoolean(), any(), any(), any());
    }

    @Test
    @DisplayName("transition：非 owner → NOT_OWNER；租约过期 → LEASE_EXPIRED")
    void transition_ownerAndLeaseGuards() {
        TaskRunRecovery otherOwner = row(RecoveryState.CLAIMED, OTHER_OWNER,
                LocalDateTime.now().plusSeconds(30));
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(otherOwner);
        assertEquals(RecoveryException.NOT_OWNER, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.DISPATCHING, OWNER))
                .getReasonCode());

        TaskRunRecovery expired = row(RecoveryState.CLAIMED, OWNER,
                LocalDateTime.now().minusSeconds(1));
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(expired);
        assertEquals(RecoveryException.LEASE_EXPIRED, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.DISPATCHING, OWNER))
                .getReasonCode());

        verify(mapper, never()).transition(anyString(), anyString(), anyString(), anyString(),
                anyBoolean(), any(), any(), any());
    }

    @Test
    @DisplayName("transition：failed 必须带 last_error；带错误时落库")
    void transition_failedRequiresError() {
        TaskRunRecovery running = row(RecoveryState.RUNNING, OWNER,
                LocalDateTime.now().plusSeconds(30));
        TaskRunRecovery failed = row(RecoveryState.FAILED, OWNER, null);
        failed.setLastError("graph crashed");
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(running, running, failed);

        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.FAILED, OWNER))
                .getReasonCode());

        when(mapper.transition(eq(RECOVERY_ID), eq(RecoveryState.RUNNING), eq(RecoveryState.FAILED),
                eq(OWNER), eq(true), isNull(), eq("graph crashed"), any())).thenReturn(1);
        TaskRunRecovery result = service.transition(RECOVERY_ID, RecoveryState.FAILED, OWNER,
                "graph crashed");
        assertEquals(RecoveryState.FAILED, result.getStatus());
    }

    @Test
    @DisplayName("transition：CAS 0 行且状态已变化 → RECOVERY_STATE_CONFLICT")
    void transition_casLostReportsStateConflict() {
        TaskRunRecovery current = row(RecoveryState.CLAIMED, OWNER,
                LocalDateTime.now().plusSeconds(30));
        TaskRunRecovery changed = row(RecoveryState.RUNNING, OWNER,
                LocalDateTime.now().plusSeconds(30));
        when(mapper.selectByRecoveryId(RECOVERY_ID)).thenReturn(current, changed);
        when(mapper.transition(anyString(), anyString(), anyString(), anyString(), anyBoolean(),
                any(), any(), any())).thenReturn(0);

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.transition(RECOVERY_ID, RecoveryState.DISPATCHING, OWNER));
        assertEquals(RecoveryException.STATE_CONFLICT, ex.getReasonCode());
    }

    // ==================================================================
    // 查询 / 统计
    // ==================================================================

    @Test
    @DisplayName("countByStatus：缺失状态补 0，顺序稳定 7 项")
    void countByStatusFillsZero() {
        when(mapper.countByStatus()).thenReturn(List.of(
                Map.of("status", RecoveryState.PENDING, "cnt", 2L),
                Map.of("status", RecoveryState.RUNNING, "cnt", 1L)));

        Map<String, Long> counts = service.countByStatus();

        assertEquals(7, counts.size());
        assertEquals(List.of("pending", "claimed", "dispatching", "running", "succeeded",
                "failed", "cancelled"), List.copyOf(counts.keySet()));
        assertEquals(2L, counts.get(RecoveryState.PENDING));
        assertEquals(1L, counts.get(RecoveryState.RUNNING));
        assertEquals(0L, counts.get(RecoveryState.SUCCEEDED));
    }

    @Test
    @DisplayName("listByTask：limit 钳制到 100；findByDedupKey 校验 64 位十六进制")
    void queryBounds() {
        when(mapper.selectByTask(TASK_ID, USER_ID, 100)).thenReturn(List.of());
        assertTrue(service.listByTask(TASK_ID, USER_ID, 1000).isEmpty());
        verify(mapper).selectByTask(TASK_ID, USER_ID, 100);

        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.findByDedupKey("short")).getReasonCode());
        assertEquals(RecoveryException.BAD_REQUEST, assertThrows(RecoveryException.class,
                () -> service.get("not-a-uuid")).getReasonCode());
    }

    @Test
    @DisplayName("dedupKey：同意图稳定、不同 reason 不同；不依赖 target_run_id")
    void dedupKeyStable() {
        String first = TaskRunRecoveryService.dedupKey(TASK_ID, SOURCE_RUN, REASON);
        String second = TaskRunRecoveryService.dedupKey(TASK_ID, SOURCE_RUN, REASON);
        String otherReason = TaskRunRecoveryService.dedupKey(TASK_ID, SOURCE_RUN, "clean_boundary");
        assertEquals(first, second);
        assertEquals(64, first.length());
        assertFalse(first.equals(otherReason));
        verify(mapper, never()).insert(any(TaskRunRecovery.class));
    }

    // ==================================================================
    // 夹具
    // ==================================================================

    private static TaskRunRecovery row(String status, String claimedBy, LocalDateTime leaseUntil) {
        TaskRunRecovery row = new TaskRunRecovery();
        row.setId(1L);
        row.setRecoveryId(RECOVERY_ID);
        row.setTaskId(TASK_ID);
        row.setUserId(USER_ID);
        row.setSourceRunId(SOURCE_RUN);
        row.setTargetRunId(TARGET_RUN);
        row.setReason(REASON);
        row.setPolicy(TaskRunRecoveryService.POLICY_WAITING_INPUT_REHANG);
        row.setStatus(status);
        row.setDedupKey(TaskRunRecoveryService.dedupKey(TASK_ID, SOURCE_RUN, REASON));
        row.setClaimedBy(claimedBy);
        row.setLeaseUntil(leaseUntil);
        row.setAttempts(0);
        row.setCreatedAt(LocalDateTime.now());
        row.setUpdatedAt(LocalDateTime.now());
        return row;
    }
}