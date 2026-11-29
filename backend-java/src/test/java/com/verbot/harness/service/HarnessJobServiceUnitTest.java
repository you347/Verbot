package com.verbot.harness.service;

import com.verbot.event.service.EventStore;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.dto.JobCancelData;
import com.verbot.harness.dto.JobListData;
import com.verbot.harness.dto.JobPublic;
import com.verbot.harness.dto.internal.InternalJobClaimData;
import com.verbot.harness.dto.internal.InternalJobCreateData;
import com.verbot.harness.dto.internal.InternalJobHeartbeatData;
import com.verbot.harness.dto.internal.InternalJobResultData;
import com.verbot.harness.dto.request.InternalJobCancelRequest;
import com.verbot.harness.dto.request.InternalJobClaimRequest;
import com.verbot.harness.dto.request.InternalJobCreateRequest;
import com.verbot.harness.dto.request.InternalJobHeartbeatRequest;
import com.verbot.harness.dto.request.InternalJobResultRequest;
import com.verbot.harness.entity.HarnessJob;
import com.verbot.harness.mapper.HarnessJobMapper;
import com.verbot.harness.metrics.HarnessMetrics;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.http.HttpStatus;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link HarnessJobService} 单元测试（H3A-J）：状态机/取消/配额/幂等/fencing，不依赖 DB。
 *
 * <p>DB 原子性（单赢家/租约清扫落库）由 {@code HarnessJobRealDbTest} 覆盖；本类钉的是
 * 「服务层在什么状态拒绝、返回什么 reason_code、写不写事件」。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class HarnessJobServiceUnitTest {

    private static final long USER_ID = 1L;

    private static final long TASK_ID = 2L;

    private static final String JOB_ID = "6f0b7c9e-2a41-4d0b-9d3b-1b7a2c4e5f60";

    private static final String TOKEN = "a".repeat(64);

    @Mock
    private HarnessJobMapper mapper;

    @Mock
    private EventStore eventStore;

    @Mock
    private HarnessSpool spool;

    private HarnessProperties properties;

    private HarnessJobService service;

    @BeforeEach
    void setUp() {
        properties = new HarnessProperties();
        properties.getJobs().setEnabled(true);
        properties.getJobs().setLeaseSeconds(30);
        properties.getJobs().setDefaultTimeoutSeconds(900);
        properties.getJobs().setMaxTimeoutSeconds(3600);
        properties.getJobs().setMaxConcurrent(8);
        properties.getJobs().setMaxConcurrentPerUser(2);
        properties.getJobs().setMaxConcurrentPerRun(2);
        properties.getJobs().setMaxQueuedPerUser(20);
        properties.getOutput().setRetentionHours(24);
        when(spool.isReady()).thenReturn(true);
        when(mapper.insert(any(HarnessJob.class))).thenReturn(1);
        when(mapper.markRunning(anyString(), anyString(), anyString(), any(), any(), anyString()))
                .thenReturn(1);
        when(mapper.cancelQueued(anyString(), any(), any())).thenReturn(1);
        when(mapper.markCancelRequested(anyString(), any())).thenReturn(1);
        when(mapper.markUnknownIfExpired(anyString(), anyString(), any())).thenReturn(1);
        when(mapper.finalizeWithToken(anyString(), anyString(), anyString(), any(), anyBoolean(),
                anyBoolean(), anyBoolean(), anyLong(), anyLong(), anyString(), any(), any(),
                any(), any()))
                .thenReturn(1);
        service = new HarnessJobService(mapper, eventStore, properties, spool, new ObjectMapper(),
                new HarnessMetrics(new SimpleMeterRegistry(), properties));
    }

    // ------------------------------------------------------------------
    // 创建
    // ------------------------------------------------------------------

    @Test
    @DisplayName("创建：总开关关闭 → 503 HARNESS_JOBS_DISABLED，且不写库")
    void create_disabled_503() {
        properties.getJobs().setEnabled(false);
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.create(createRequest(900)));
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, ex.getStatus());
        assertEquals("HARNESS_JOBS_DISABLED", ex.getReasonCode());
        verify(mapper, never()).insert(any(HarnessJob.class));
    }

    @Test
    @DisplayName("创建：spool 不可写 → 503 HARNESS_SPOOL_UNAVAILABLE（fail-closed）")
    void create_spoolUnavailable_503() {
        when(spool.isReady()).thenReturn(false);
        when(spool.unavailableReason()).thenReturn("disk full");
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.create(createRequest(900)));
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, ex.getStatus());
        assertEquals("HARNESS_SPOOL_UNAVAILABLE", ex.getReasonCode());
        verify(mapper, never()).insert(any(HarnessJob.class));
    }

    @Test
    @DisplayName("创建：任务不存在/软删 → 404（不枚举）")
    void create_taskMissingOrDeleted_404() {
        when(mapper.selectTaskScopeForUpdate(TASK_ID)).thenReturn(null);
        assertEquals(HttpStatus.NOT_FOUND,
                assertThrows(HarnessJobException.class,
                        () -> service.create(createRequest(900))).getStatus());

        when(mapper.selectTaskScopeForUpdate(TASK_ID)).thenReturn(taskScope(1));
        assertEquals(HttpStatus.NOT_FOUND,
                assertThrows(HarnessJobException.class,
                        () -> service.create(createRequest(900))).getStatus());
        verify(mapper, never()).insert(any(HarnessJob.class));
    }

    @Test
    @DisplayName("创建加锁顺序：tasks 当前读 → users 行锁 → 幂等读 → queued 配额 → insert")
    void create_locksUserBeforeQuotaAndInsert() {
        stubCreateOwnership();
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.countQueuedByUser(USER_ID)).thenReturn(0L);

        service.create(createRequest(900));

        InOrder inOrder = inOrder(mapper);
        inOrder.verify(mapper).selectTaskScopeForUpdate(TASK_ID);
        inOrder.verify(mapper).lockUserRow(USER_ID);
        inOrder.verify(mapper).selectByIdempotencyKey(anyString());
        inOrder.verify(mapper).countQueuedByUser(USER_ID);
        inOrder.verify(mapper).insert(any(HarnessJob.class));
        // create 不得复用 retry 的 lockActiveUser（软删用户会被它变成新的 404）
        verify(mapper, never()).lockActiveUser(anyLong());
        // 归属解析不得走普通读（REPEATABLE READ 下会先建快照，锁内计数失真）
        verify(mapper, never()).selectTaskScope(anyLong());
    }

    @Test
    @DisplayName("创建：users 行不存在 → 404；行存在（含软删）→ 照常创建，不因加锁改判 404")
    void create_userLockDoesNotChange404Semantics() {
        when(mapper.selectTaskScopeForUpdate(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.lockUserRow(USER_ID)).thenReturn(null);
        assertEquals(HttpStatus.NOT_FOUND,
                assertThrows(HarnessJobException.class,
                        () -> service.create(createRequest(900))).getStatus());
        verify(mapper, never()).insert(any(HarnessJob.class));

        // lockUserRow 命中 → 继续：create 的 404 只由 tasks 归属决定
        when(mapper.lockUserRow(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.countQueuedByUser(USER_ID)).thenReturn(0L);
        assertEquals("queued", service.create(createRequest(900)).state());
    }

    @Test
    @DisplayName("创建：timeout 钳制到 [1, max-timeout]（0→默认 900；99999→3600）")
    void create_clampsTimeout() {
        stubCreateOwnership();
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.countQueuedByUser(USER_ID)).thenReturn(0L);

        InternalJobCreateData first = service.create(createRequest(0));
        ArgumentCaptor<HarnessJob> captor = ArgumentCaptor.forClass(HarnessJob.class);
        verify(mapper).insert(captor.capture());
        assertEquals(900, captor.getValue().getTimeoutSeconds());
        assertEquals(0, captor.getValue().getRetryDepth());
        assertNull(captor.getValue().getRetryOfJobId());
        assertEquals(900, first.timeoutSeconds());
        assertEquals("queued", first.state());
        // H2-03 / L2：新建必须显式告知 created=true（与幂等命中区分）
        assertTrue(first.created());
        assertEquals(USER_ID, first.userId());
        assertEquals(TASK_ID, first.taskId());

        // 事件同事务写 job_queued
        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(events.capture());
        assertEquals("job_queued", events.getValue().eventType());
        assertEquals("job:" + first.jobId() + ":queued", events.getValue().semanticKey());

        InternalJobCreateData second = service.create(createRequest(99_999));
        assertEquals(3600, second.timeoutSeconds());
    }

    @Test
    @DisplayName("创建幂等：同 idempotency_key 返回已有 Job，不重复 insert/事件")
    void create_idempotent() {
        HarnessJob existing = job(HarnessJobState.QUEUED);
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(existing);
        stubCreateOwnership();

        InternalJobCreateData data = service.create(createRequest(900));
        assertEquals(JOB_ID, data.jobId());
        // H2-03 / L2：幂等命中 → created=false（Python 侧据此不再说「已提交」）
        assertFalse(data.created());
        verify(mapper, never()).insert(any(HarnessJob.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("创建：同一幂等键用于其它任务 → 409 IDEMPOTENCY_CONFLICT")
    void create_idempotentCrossTask_409() {
        HarnessJob existing = job(HarnessJobState.QUEUED);
        existing.setTaskId(999L);
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(existing);
        stubCreateOwnership();

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.create(createRequest(900)));
        assertEquals(HttpStatus.CONFLICT, ex.getStatus());
        assertEquals("IDEMPOTENCY_CONFLICT", ex.getReasonCode());
    }

    @Test
    @DisplayName("创建配额：单用户 queued 达上限 → 429 JOB_LIMIT_EXCEEDED")
    void create_queuedQuota_429() {
        stubCreateOwnership();
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.countQueuedByUser(USER_ID)).thenReturn(20L);

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.create(createRequest(900)));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, ex.getStatus());
        assertEquals("JOB_LIMIT_EXCEEDED", ex.getReasonCode());
        verify(mapper, never()).insert(any(HarnessJob.class));
    }

    // ------------------------------------------------------------------
    // claim / heartbeat / result
    // ------------------------------------------------------------------

    @Test
    @DisplayName("claim：queued → running，生成 64 位 token，写 job_started")
    void claim_success() {
        HarnessJob queued = job(HarnessJobState.QUEUED);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(queued);
        stubQuotaOk();

        InternalJobClaimData data = service.claim(JOB_ID, new InternalJobClaimRequest("worker-1"));
        assertEquals("running", data.state());
        assertEquals("worker-1", data.workerId());
        assertEquals(64, data.fencingToken().length());
        assertNotNull(data.leaseExpiresAt());
        assertEquals(1, data.attemptNo());
        assertEquals("1/2/" + JOB_ID, data.spoolRef());

        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(events.capture());
        assertEquals("job_started", events.getValue().eventType());
    }

    @Test
    @DisplayName("claim：同一 worker 重复领取 → 返回已有 token（幂等，不再写事件）")
    void claim_sameWorkerIdempotent() {
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        running.setLeaseExpiresAt(LocalDateTime.now().plusSeconds(30));
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(running);

        InternalJobClaimData data = service.claim(JOB_ID, new InternalJobClaimRequest("worker-1"));
        assertEquals(TOKEN, data.fencingToken());
        verify(mapper, never()).markRunning(anyString(), anyString(), anyString(), any(), any(), anyString());
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("claim：不同 worker / 终态 → 409 JOB_NOT_CLAIMABLE")
    void claim_notClaimable_409() {
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(running);
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.claim(JOB_ID, new InternalJobClaimRequest("worker-2")));
        assertEquals(HttpStatus.CONFLICT, ex.getStatus());
        assertEquals("JOB_NOT_CLAIMABLE", ex.getReasonCode());

        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.SUCCEEDED));
        HarnessJobException terminal = assertThrows(HarnessJobException.class,
                () -> service.claim(JOB_ID, new InternalJobClaimRequest("worker-2")));
        assertEquals("JOB_NOT_CLAIMABLE", terminal.getReasonCode());
    }

    @Test
    @DisplayName("claim 配额：单用户 running 达上限 → 429 JOB_LIMIT_EXCEEDED")
    void claim_quota_429() {
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.QUEUED));
        when(mapper.countActiveRunning()).thenReturn(0L);
        when(mapper.countActiveRunningByUser(USER_ID)).thenReturn(2L);

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.claim(JOB_ID, new InternalJobClaimRequest("worker-1")));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, ex.getStatus());
        assertEquals("JOB_LIMIT_EXCEEDED", ex.getReasonCode());
        verify(mapper, never()).markRunning(anyString(), anyString(), anyString(), any(), any(), anyString());
    }

    @Test
    @DisplayName("heartbeat：旧 token → 409 FENCING_STALE；非 running → 409 JOB_NOT_RUNNING")
    void heartbeat_rejects() {
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        when(mapper.selectById(JOB_ID)).thenReturn(running);
        HarnessJobException stale = assertThrows(HarnessJobException.class,
                () -> service.heartbeat(JOB_ID, new InternalJobHeartbeatRequest("worker-1",
                        "b".repeat(64), null, null, null)));
        assertEquals("FENCING_STALE", stale.getReasonCode());

        HarnessJob succeeded = job(HarnessJobState.SUCCEEDED);
        succeeded.setWorkerId("worker-1");
        succeeded.setFencingToken(TOKEN);
        when(mapper.selectById(JOB_ID)).thenReturn(succeeded);
        HarnessJobException notRunning = assertThrows(HarnessJobException.class,
                () -> service.heartbeat(JOB_ID, new InternalJobHeartbeatRequest("worker-1", TOKEN,
                        "container-1", 10L, 0L)));
        assertEquals("JOB_NOT_RUNNING", notRunning.getReasonCode());
    }

    @Test
    @DisplayName("result：终态同状态幂等；异状态 409 JOB_STATE_CONFLICT（终态不可逆）")
    void result_terminalIdempotentAndImmutable() {
        HarnessJob succeeded = job(HarnessJobState.SUCCEEDED);
        succeeded.setWorkerId("worker-1");
        succeeded.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(succeeded);

        InternalJobResultData idempotent = service.result(JOB_ID,
                resultRequest("succeeded", "worker-1", TOKEN));
        assertEquals("succeeded", idempotent.state());
        verify(mapper, never()).finalizeWithToken(anyString(), anyString(), anyString(), any(),
                anyBoolean(), anyBoolean(), anyBoolean(), anyLong(), anyLong(), anyString(),
                any(), any(), any(), any());

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.result(JOB_ID, resultRequest("failed", "worker-1", TOKEN)));
        assertEquals("JOB_STATE_CONFLICT", ex.getReasonCode());
    }

    @Test
    @DisplayName("result：旧 token → 409 FENCING_STALE，不落库")
    void result_staleToken() {
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(running);

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.result(JOB_ID, resultRequest("succeeded", "worker-1", "c".repeat(64))));
        assertEquals(HttpStatus.CONFLICT, ex.getStatus());
        assertEquals("FENCING_STALE", ex.getReasonCode());
    }

    @Test
    @DisplayName("result：running → succeeded 写终态 + job_succeeded 事件（含 retention）")
    void result_success() {
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(running);

        InternalJobResultData data = service.result(JOB_ID,
                resultRequest("succeeded", "worker-1", TOKEN));
        assertEquals("succeeded", data.state());
        assertNotNull(data.finishedAt());
        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(events.capture());
        assertEquals("job_succeeded", events.getValue().eventType());

        verify(mapper).finalizeWithToken(eq(JOB_ID), eq(TOKEN), eq("succeeded"), eq(0),
                eq(false), eq(false), eq(false), anyLong(), anyLong(), anyString(), isNull(),
                isNull(), any(LocalDateTime.class), any(LocalDateTime.class));
    }

    @Test
    @DisplayName("内部取消：cancel_requested + confirmed=false → cancel_failed；running 无请求 → 409")
    void internalCancel_notConfirmed() {
        HarnessJob requested = job(HarnessJobState.CANCEL_REQUESTED);
        requested.setWorkerId("worker-1");
        requested.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(requested);

        JobCancelData data = service.internalCancel(JOB_ID,
                new InternalJobCancelRequest("worker-1", TOKEN, false, "kill failed"));
        assertEquals("cancel_failed", data.state());
        assertFalse(data.confirmed());

        // 契约：只有 cancel_requested 接受取消回报（running 不能跳过「请求取消」直接终态）
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setWorkerId("worker-1");
        running.setFencingToken(TOKEN);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(running);
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.internalCancel(JOB_ID,
                        new InternalJobCancelRequest("worker-1", TOKEN, true, null)));
        assertEquals("JOB_STATE_CONFLICT", ex.getReasonCode());
    }

    // ------------------------------------------------------------------
    // 人工 retry
    // ------------------------------------------------------------------

    @Test
    @DisplayName("人工 retry 状态矩阵：仅 failed/timed_out 新建 Job，其余状态一律 409")
    void retry_stateMatrix() {
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        for (String state : HarnessJobState.ALL) {
            HarnessJob original = job(state);
            original.setRetryDepth(0);
            when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
            if (HarnessJobState.isRetryable(state)) {
                assertEquals("queued", service.retry(USER_ID, JOB_ID).job().state(), state);
            } else {
                HarnessJobException ex = assertThrows(HarnessJobException.class,
                        () -> service.retry(USER_ID, JOB_ID), state);
                assertEquals(HttpStatus.CONFLICT, ex.getStatus(), state);
                assertEquals("JOB_NOT_RETRYABLE", ex.getReasonCode(), state);
            }
        }
        verify(mapper, times(2)).insert(any(HarnessJob.class));
        verify(eventStore, times(2)).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("人工 retry：复制执行元数据、重置运行态、固定 sha256 幂等键并同事务写事件")
    void retry_createsQueuedCopyAndEvent() throws Exception {
        HarnessJob original = job(HarnessJobState.FAILED);
        original.setRetryOfJobId("11111111-1111-1111-1111-111111111111");
        original.setRetryDepth(1);
        original.setTimeoutSeconds(1234);
        original.setAttemptNo(4);
        original.setExitCode(9);
        original.setFinishedAt(LocalDateTime.now());
        original.setErrorCode("exec_failed");
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);

        var data = service.retry(USER_ID, JOB_ID);
        ArgumentCaptor<HarnessJob> jobs = ArgumentCaptor.forClass(HarnessJob.class);
        verify(mapper).insert(jobs.capture());
        HarnessJob created = jobs.getValue();
        assertFalse(created.getJobId().equals(JOB_ID));
        assertEquals(JOB_ID, created.getRetryOfJobId());
        assertEquals(2, created.getRetryDepth());
        assertEquals("queued", created.getState());
        assertEquals(0, created.getAttemptNo());
        assertEquals(original.getTaskId(), created.getTaskId());
        assertEquals(original.getRunId(), created.getRunId());
        assertEquals(original.getAgentId(), created.getAgentId());
        assertEquals(original.getUserId(), created.getUserId());
        assertEquals(original.getTool(), created.getTool());
        assertEquals(original.getArgsHash(), created.getArgsHash());
        assertEquals(original.getArgsPreview(), created.getArgsPreview());
        assertEquals(1234, created.getTimeoutSeconds());
        assertFalse(Boolean.TRUE.equals(created.getTimedOut()));
        assertFalse(Boolean.TRUE.equals(created.getCancelled()));
        assertFalse(Boolean.TRUE.equals(created.getTruncated()));
        assertEquals(0L, created.getStdoutBytes());
        assertEquals(0L, created.getStderrBytes());
        assertEquals("", created.getSpoolRef());
        assertNull(created.getExitCode());
        assertNull(created.getFinishedAt());
        assertEquals("failed", original.getState(), "原 Job 不得被修改");

        String expectedKey = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(("job-retry|" + USER_ID + "|" + JOB_ID).getBytes(StandardCharsets.UTF_8)));
        assertEquals(expectedKey, created.getIdempotencyKey());
        assertEquals(created.getJobId(), data.job().jobId());
        assertEquals(JOB_ID, data.retriedFrom());
        assertEquals(2, data.retryDepth());
        assertEquals(JOB_ID, data.job().retryOfJobId());
        assertEquals(2, data.job().retryDepth());

        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(events.capture());
        assertEquals("job_retry_requested", events.getValue().eventType());
        assertEquals("job:" + created.getJobId() + ":retry_requested",
                events.getValue().semanticKey());
        assertTrue(events.getValue().payloadJson().contains("\"job_id\":\"" + created.getJobId() + "\""));
        assertTrue(events.getValue().payloadJson().contains("\"retry_of_job_id\":\"" + JOB_ID + "\""));
        assertTrue(events.getValue().payloadJson().contains("\"retry_depth\":2"));
    }

    @Test
    @DisplayName("人工 retry：timeout 按当前 max-timeout 重新钳制（H2-03/L4，不继承旧上限）")
    void retry_reclampsTimeout() {
        properties.getJobs().setMaxTimeoutSeconds(600);
        HarnessJob original = job(HarnessJobState.FAILED);
        original.setTimeoutSeconds(3600);
        original.setRetryDepth(0);
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);

        var data = service.retry(USER_ID, JOB_ID);
        ArgumentCaptor<HarnessJob> jobs = ArgumentCaptor.forClass(HarnessJob.class);
        verify(mapper).insert(jobs.capture());
        assertEquals(600, jobs.getValue().getTimeoutSeconds(),
                "原 Job 的 3600s 必须被当前上限 600s 钳制");
        assertEquals(600, data.job().timeoutSeconds());
    }

    @Test
    @DisplayName("人工 retry 幂等：重复请求返回同一新 Job，不重复 insert/事件")
    void retry_idempotent() {
        HarnessJob original = job(HarnessJobState.FAILED);
        original.setRetryDepth(0);
        HarnessJob existing = job(HarnessJobState.QUEUED);
        existing.setJobId("22222222-2222-2222-2222-222222222222");
        existing.setRetryOfJobId(JOB_ID);
        existing.setRetryDepth(1);
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(existing);

        var first = service.retry(USER_ID, JOB_ID);
        var second = service.retry(USER_ID, JOB_ID);
        assertEquals(existing.getJobId(), first.job().jobId());
        assertEquals(first.job().jobId(), second.job().jobId());
        verify(mapper, never()).insert(any(HarnessJob.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("人工 retry M4：撞 uk_harness_jobs_retry_of 后按来源回读，返回同一直接 retry")
    void retry_duplicateOnRetryOfJobIdReturnsSameJob() {
        HarnessJob original = job(HarnessJobState.FAILED);
        original.setRetryDepth(0);
        HarnessJob winner = job(HarnessJobState.QUEUED);
        winner.setJobId("33333333-3333-3333-3333-333333333333");
        winner.setRetryOfJobId(JOB_ID);
        winner.setRetryDepth(1);
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.insert(any(HarnessJob.class)))
                .thenThrow(new org.springframework.dao.DuplicateKeyException("uk_harness_jobs_retry_of"));
        when(mapper.selectByRetryOfJobId(JOB_ID)).thenReturn(winner);

        var data = service.retry(USER_ID, JOB_ID);
        assertEquals(winner.getJobId(), data.job().jobId());
        assertEquals(JOB_ID, data.retriedFrom());
        verify(mapper).selectByRetryOfJobId(JOB_ID);
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("人工 retry 层数：depth=3 → 409 JOB_RETRY_LIMIT，不写库/事件")
    void retry_depthLimit() {
        HarnessJob original = job(HarnessJobState.TIMED_OUT);
        original.setRetryDepth(3);
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID));
        assertEquals("JOB_RETRY_LIMIT", ex.getReasonCode());
        verify(mapper, never()).insert(any(HarnessJob.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("人工 retry 归属：非 UUID→400；跨用户/任务软删/用户软注销→404")
    void retry_ownership() {
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, "not-a-uuid")).getStatus());
        verify(mapper, never()).lockActiveUser(anyLong());

        when(mapper.lockActiveUser(USER_ID)).thenReturn(null);
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID)).getStatus());

        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        HarnessJob other = job(HarnessJobState.FAILED);
        other.setUserId(2L);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(other);
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID)).getStatus());

        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.FAILED));
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(1));
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID)).getStatus());
        verify(mapper, never()).insert(any(HarnessJob.class));
    }

    @Test
    @DisplayName("人工 retry 开关/spool/queued 配额：503/503/429，均不写库")
    void retry_guards() {
        properties.getJobs().setEnabled(false);
        assertEquals("HARNESS_JOBS_DISABLED", assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID)).getReasonCode());
        properties.getJobs().setEnabled(true);

        when(spool.isReady()).thenReturn(false);
        when(spool.unavailableReason()).thenReturn("disk full");
        assertEquals("HARNESS_SPOOL_UNAVAILABLE", assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID)).getReasonCode());
        when(spool.isReady()).thenReturn(true);

        HarnessJob original = job(HarnessJobState.FAILED);
        original.setRetryDepth(0);
        when(mapper.lockActiveUser(USER_ID)).thenReturn(USER_ID);
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(original);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectByIdempotencyKey(anyString())).thenReturn(null);
        when(mapper.countQueuedByUser(USER_ID)).thenReturn(20L);
        HarnessJobException quota = assertThrows(HarnessJobException.class,
                () -> service.retry(USER_ID, JOB_ID));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, quota.getStatus());
        assertEquals("JOB_LIMIT_EXCEEDED", quota.getReasonCode());
        verify(mapper, never()).insert(any(HarnessJob.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("claim 内部响应携带 retry_of_job_id/retry_depth，供 Python 复制重放参数")
    void claim_exposesRetryMetadata() {
        HarnessJob queued = job(HarnessJobState.QUEUED);
        queued.setRetryOfJobId(JOB_ID);
        queued.setRetryDepth(2);
        when(mapper.selectForUpdate(queued.getJobId())).thenReturn(queued);

        InternalJobClaimData data = service.claim(queued.getJobId(),
                new InternalJobClaimRequest("worker-retry"));
        assertEquals(JOB_ID, data.retryOfJobId());
        assertEquals(2, data.retryDepth());
    }

    // ------------------------------------------------------------------
    // 公共取消 / 列表 / 详情
    // ------------------------------------------------------------------

    @Test
    @DisplayName("公共取消：queued → cancelled(confirmed=true)；running → cancel_requested(false)")
    void userCancel_queuedAndRunning() {
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.QUEUED));
        JobCancelData queued = service.userCancel(USER_ID, JOB_ID);
        assertEquals("cancelled", queued.state());
        assertTrue(queued.confirmed());

        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.RUNNING));
        JobCancelData running = service.userCancel(USER_ID, JOB_ID);
        assertEquals("cancel_requested", running.state());
        assertFalse(running.confirmed());
    }

    @Test
    @DisplayName("公共取消：unknown → 409 JOB_UNKNOWN；cancelled 幂等 confirmed；其它终态 200 confirmed=false")
    void userCancel_unknownAndTerminal() {
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.UNKNOWN));
        HarnessJobException unknown = assertThrows(HarnessJobException.class,
                () -> service.userCancel(USER_ID, JOB_ID));
        assertEquals("JOB_UNKNOWN", unknown.getReasonCode());

        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.CANCELLED));
        assertTrue(service.userCancel(USER_ID, JOB_ID).confirmed());

        when(mapper.selectForUpdate(JOB_ID)).thenReturn(job(HarnessJobState.FAILED));
        JobCancelData failed = service.userCancel(USER_ID, JOB_ID);
        assertEquals("failed", failed.state());
        assertFalse(failed.confirmed());
    }

    @Test
    @DisplayName("公共读：跨用户/任务软删 → 404；job_id 非 UUID → 400")
    void publicRead_notFound() {
        HarnessJob others = job(HarnessJobState.QUEUED);
        others.setUserId(2L);
        when(mapper.selectById(JOB_ID)).thenReturn(others);
        assertEquals(HttpStatus.NOT_FOUND,
                assertThrows(HarnessJobException.class,
                        () -> service.detail(USER_ID, JOB_ID)).getStatus());

        HarnessJob own = job(HarnessJobState.QUEUED);
        when(mapper.selectById(JOB_ID)).thenReturn(own);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(1));
        assertEquals(HttpStatus.NOT_FOUND,
                assertThrows(HarnessJobException.class,
                        () -> service.detail(USER_ID, JOB_ID)).getStatus());

        assertEquals(HttpStatus.BAD_REQUEST,
                assertThrows(HarnessJobException.class,
                        () -> service.detail(USER_ID, "not-a-uuid")).getStatus());
    }

    @Test
    @DisplayName("公共列表：limit 钳制 1..100，next_cursor 为最后一条 job_id")
    void list_limitAndCursor() {
        HarnessJob a = job(HarnessJobState.QUEUED);
        HarnessJob b = job(HarnessJobState.QUEUED);
        b.setJobId("9a0b7c9e-2a41-4d0b-9d3b-1b7a2c4e5f60");
        // limit=500 → 钳到 100，查询 LIMIT 101；返回 2 条 < 101 → 无下一页
        when(mapper.selectUserJobs(eq(USER_ID), isNull(), isNull(), isNull(), isNull(), eq(101)))
                .thenReturn(List.of(a, b));
        JobListData wide = service.list(USER_ID, null, null, 500, null);
        assertEquals(2, wide.jobs().size());
        assertNull(wide.nextCursor());

        // limit=1 → 查询 LIMIT 2；有第 2 条 → 只返回 1 条并给 next_cursor
        when(mapper.selectUserJobs(eq(USER_ID), isNull(), isNull(), isNull(), isNull(), eq(2)))
                .thenReturn(List.of(a, b));
        JobListData page = service.list(USER_ID, null, null, 1, null);
        assertEquals(1, page.jobs().size());
        assertEquals(a.getJobId(), page.nextCursor());

        HarnessJobException badState = assertThrows(HarnessJobException.class,
                () -> service.list(USER_ID, null, "bogus", null, null));
        assertEquals(HttpStatus.BAD_REQUEST, badState.getStatus());

        when(mapper.selectCursorCreatedAt(USER_ID, "unknown-cursor")).thenReturn(null);
        assertEquals(HttpStatus.BAD_REQUEST,
                assertThrows(HarnessJobException.class,
                        () -> service.list(USER_ID, null, null, null, "unknown-cursor")).getStatus());
    }

    @Test
    @DisplayName("公共详情：JobPublic 不含内部字段（worker/token/container/spool/lease）")
    void detail_publicFieldsOnly() {
        HarnessJob own = job(HarnessJobState.RUNNING);
        own.setWorkerId("worker-1");
        own.setFencingToken(TOKEN);
        own.setContainerName("container-1");
        own.setSpoolRef("1/2/" + JOB_ID);
        own.setLeaseExpiresAt(LocalDateTime.now().plusSeconds(30));
        when(mapper.selectById(JOB_ID)).thenReturn(own);
        when(mapper.selectTaskScope(TASK_ID)).thenReturn(taskScope(0));

        JobPublic view = service.detail(USER_ID, JOB_ID);
        assertEquals(JOB_ID, view.jobId());
        assertEquals("running", view.state());
        // record 组件的字段集合即契约冻结的 JobPublic；内部字段只能经内部 DTO 暴露
        List<String> components = List.of(JobPublic.class.getRecordComponents()).stream()
                .map(java.lang.reflect.RecordComponent::getName).toList();
        for (String forbidden : List.of("workerId", "fencingToken", "containerName", "spoolRef",
                "leaseExpiresAt", "idempotencyKey", "argsHash", "argsPreview")) {
            assertFalse(components.contains(forbidden), "公共 DTO 不得含 " + forbidden);
        }
    }

    // ------------------------------------------------------------------
    // Task stop 级联 / 租约清扫
    // ------------------------------------------------------------------

    @Test
    @DisplayName("cancelByRun：queued→cancelled、running→cancel_requested，各写一条事件")
    void cancelByRun_cascade() {
        HarnessJob queued = job(HarnessJobState.QUEUED);
        queued.setRunId("run-1");
        HarnessJob running = job(HarnessJobState.RUNNING);
        running.setRunId("run-1");
        running.setJobId(UUID.randomUUID().toString());
        when(mapper.selectCancelableJobIdsByRun("run-1"))
                .thenReturn(List.of(queued.getJobId(), running.getJobId()));
        when(mapper.selectForUpdate(queued.getJobId())).thenReturn(queued);
        when(mapper.selectForUpdate(running.getJobId())).thenReturn(running);

        assertEquals(2, service.cancelByRun("run-1"));
        verify(mapper).cancelQueued(eq(queued.getJobId()), any(), any());
        verify(mapper).markCancelRequested(eq(running.getJobId()), any());

        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore, times(2)).appendBusinessEvent(events.capture());
        assertEquals(List.of("job_cancelled", "job_cancel_requested"),
                events.getAllValues().stream().map(EventStore.BusinessEvent::eventType).toList());
    }

    @Test
    @DisplayName("租约清扫：running 过期 → unknown + 清 token + job_unknown（semantic_key=null）")
    void sweep_marksUnknown() {
        HarnessJob expired = job(HarnessJobState.RUNNING);
        expired.setWorkerId("worker-1");
        expired.setFencingToken(TOKEN);
        expired.setLeaseExpiresAt(LocalDateTime.now().minusSeconds(5));
        when(mapper.selectExpiredJobIds(any())).thenReturn(List.of(JOB_ID));
        when(mapper.selectForUpdate(JOB_ID)).thenReturn(expired);

        assertEquals(1, service.sweepExpiredLeases());
        verify(mapper).markUnknownIfExpired(eq(JOB_ID), eq(HarnessJobState.RUNNING), any());

        ArgumentCaptor<EventStore.BusinessEvent> events =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(events.capture());
        assertEquals("job_unknown", events.getValue().eventType());
        assertNull(events.getValue().semanticKey());
        assertTrue(events.getValue().payloadJson().contains(JOB_ID));
    }

    @Test
    @DisplayName("awaitRunTerminal：无 Job → true；非终态超时 → false；转终态后 → true")
    void awaitRunTerminal_scenarios() {
        when(mapper.countNonTerminalByRun("run-none")).thenReturn(0L);
        assertTrue(service.awaitRunTerminal("run-none", Duration.ofMillis(10)),
                "无 Job 必须立即确认");

        when(mapper.countNonTerminalByRun("run-pending")).thenReturn(1L);
        assertFalse(service.awaitRunTerminal("run-pending", Duration.ofMillis(50)),
                "存在非终态 Job 时超时返回 false");

        when(mapper.countNonTerminalByRun("run-late")).thenReturn(1L, 0L);
        assertTrue(service.awaitRunTerminal("run-late", Duration.ofSeconds(2)),
                "轮询期间 Job 收口后必须返回 true");
    }

    @Test
    @DisplayName("awaitRunTerminal：run_id 为空 → true，不查库（无 Job 可等）")
    void awaitRunTerminal_blankRun() {
        assertTrue(service.awaitRunTerminal(null, Duration.ofSeconds(5)));
        assertTrue(service.awaitRunTerminal("  ", Duration.ofSeconds(5)));
        verify(mapper, never()).countNonTerminalByRun(anyString());
    }

    // ------------------------------------------------------------------
    // fixtures
    // ------------------------------------------------------------------

    private static void stubQuotaOk() {
        // 配额查询在 claim 成功路径上会调用；由各测试自行 stub（此方法仅表意）
    }

    /** create 的归属 + 用户行锁（M1）：当前读 tasks → 锁 users 行。 */
    private void stubCreateOwnership() {
        when(mapper.selectTaskScopeForUpdate(TASK_ID)).thenReturn(taskScope(0));
        when(mapper.lockUserRow(USER_ID)).thenReturn(USER_ID);
    }

    private static Map<String, Object> taskScope(int deleted) {
        Map<String, Object> scope = new HashMap<>();
        scope.put("user_id", USER_ID);
        scope.put("agent_id", 10L);
        scope.put("is_deleted", deleted);
        return scope;
    }

    private static InternalJobCreateRequest createRequest(int timeoutSeconds) {
        return new InternalJobCreateRequest(TASK_ID, "run-1", "shell_exec", "d".repeat(64),
                "e".repeat(64), "echo hi", timeoutSeconds);
    }

    private static InternalJobResultRequest resultRequest(String state, String worker, String token) {
        return new InternalJobResultRequest(worker, token, state, 0, false, false, false,
                10L, 0L, null, null, "1/2/" + JOB_ID);
    }

    private static HarnessJob job(String state) {
        HarnessJob job = new HarnessJob();
        job.setJobId(JOB_ID);
        job.setIdempotencyKey("d".repeat(64));
        job.setTaskId(TASK_ID);
        job.setRunId("run-1");
        job.setAgentId(10L);
        job.setUserId(USER_ID);
        job.setTool("shell_exec");
        job.setArgsHash("e".repeat(64));
        job.setArgsPreview("echo hi");
        job.setState(state);
        job.setAttemptNo(0);
        job.setTimeoutSeconds(900);
        job.setTimedOut(false);
        job.setCancelled(false);
        job.setTruncated(false);
        job.setStdoutBytes(0L);
        job.setStderrBytes(0L);
        job.setSpoolRef("");
        job.setCreatedAt(LocalDateTime.now().minusSeconds(5));
        return job;
    }
}