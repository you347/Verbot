package com.verbot.task.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.InternalToolPermissionRegisterRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ToolPermissionService} 单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖 V2-A1 的 Java 侧口径：注册幂等与归属校验、owner-only pending、
 * 回执「不存在 404 / 过期 410 / 同决定 200 幂等 / 异决定 409 / 转发失败可重试」，
 * 以及转发必须携带 request_id + args_hash + policy_version + tool。</p>
 */
@ExtendWith(MockitoExtension.class)
class ToolPermissionServiceTest {

    private static final long TASK_ID = 11L;
    private static final long USER_ID = 1L;
    private static final long AGENT_ID = 7L;
    private static final String REQUEST_ID = "req-abc123";
    private static final String HASH = "a".repeat(64);

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private TaskRunMapper taskRunMapper;

    @Mock
    private ToolPermissionRepository repository;

    @Mock
    private ToolPermissionPythonClient pythonClient;

    private ToolPermissionService service;

    @BeforeEach
    void setUp() {
        service = new ToolPermissionService(
                taskMapper, taskRunMapper, repository, pythonClient, new ObjectMapper());
    }

    @Test
    @DisplayName("注册：归属一致 → 写入 requested，args/hash/policy 原样落库")
    void register_insertsRequested() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.empty());
        when(repository.insertIfAbsent(any())).thenReturn(true);

        ToolPermissionPendingData data = service.register(registerRequest());

        assertEquals(REQUEST_ID, data.requestId());
        assertEquals("requested", data.status());
        assertEquals("shell_exec", data.tool());
        assertEquals("command", data.args().keySet().stream().findFirst().orElse(""));
        assertEquals(HASH, data.argsHash());
        assertEquals("pv-1", data.policyVersion());
        assertEquals("run-1", data.runId());
        assertNotNull(data.expiresAt());
        // 旧客户端不传 reason_code：落 NULL（不回填、不伪造）。
        assertNull(data.reasonCode());

        ArgumentCaptor<ToolPermissionRecord> captor = ArgumentCaptor.forClass(ToolPermissionRecord.class);
        verify(repository).insertIfAbsent(captor.capture());
        ToolPermissionRecord written = captor.getValue();
        assertEquals("requested", written.status());
        assertNull(written.reasonCode());
        assertEquals(HASH, written.argsHash());
        assertEquals("pv-1", written.policyVersion());
        assertEquals(USER_ID, written.userId());
        assertEquals(AGENT_ID, written.agentId());
        assertTrue(written.expiresAt().isAfter(LocalDateTime.now()));
    }

    @Test
    @DisplayName("注册重复：返回首次结果，不覆盖 args_hash/policy_version")
    void register_duplicate_returnsFirstResult() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        ToolPermissionRecord existing = record(
                "requested", null, HASH, "pv-first", "run-1", LocalDateTime.now().plusSeconds(60));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(existing));

        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setArgsHash("b".repeat(64));
        request.setPolicyVersion("pv-second");
        ToolPermissionPendingData data = service.register(request);

        assertEquals(HASH, data.argsHash());
        assertEquals("pv-first", data.policyVersion());
        verify(repository, never()).insertIfAbsent(any());
    }

    @Test
    @DisplayName("注册：他人任务 → 404（不枚举）")
    void register_foreignTask_notFound() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, 2L, AGENT_ID, null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.register(registerRequest()));

        assertEquals(40401, ex.getCode());
        verify(repository, never()).insertIfAbsent(any());
    }

    @Test
    @DisplayName("注册：run 不属于该 task → 404")
    void register_runMismatch_notFound() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.register(registerRequest()));

        assertEquals(40401, ex.getCode());
    }

    @Test
    @DisplayName("注册：approval_task 必须是本任务或直接父任务 → 否则 404")
    void register_approvalTaskMustBeSelfOrParent() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskMapper.selectById(99L)).thenReturn(ownedTask(99L, USER_ID, AGENT_ID, null));
        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setApprovalTaskId(99L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.register(request));

        assertEquals(40401, ex.getCode());
        verify(repository, never()).insertIfAbsent(any());
    }

    @Test
    @DisplayName("注册：args_hash 非法 → 40001（绑定字段不可伪造）")
    void register_badHash_paramInvalid() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setArgsHash("not-a-hash");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.register(request));

        assertEquals(40001, ex.getCode());
        verify(repository, never()).insertIfAbsent(any());
    }

    @Test
    @DisplayName("注册：reason_code 透传入库并回读（R-03P additive）")
    void register_persistsReasonCode() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.empty());
        when(repository.insertIfAbsent(any())).thenReturn(true);
        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setReasonCode("policy");

        ToolPermissionPendingData data = service.register(request);

        assertEquals("policy", data.reasonCode());
        ArgumentCaptor<ToolPermissionRecord> captor = ArgumentCaptor.forClass(ToolPermissionRecord.class);
        verify(repository).insertIfAbsent(captor.capture());
        assertEquals("policy", captor.getValue().reasonCode());
    }

    @Test
    @DisplayName("注册：reason_code 非法枚举 → 40001，不落库（枚举校验）")
    void register_unknownReasonCode_paramInvalid() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setReasonCode("user_denied");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.register(request));

        assertEquals(40001, ex.getCode());
        verify(repository, never()).insertIfAbsent(any());
    }

    @Test
    @DisplayName("注册：reason_code 空串按 NULL 落库（旧客户端/空字段兼容）")
    void register_blankReasonCode_normalizedToNull() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(taskRunMapper.selectOne(any())).thenReturn(run(TASK_ID, "run-1"));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.empty());
        when(repository.insertIfAbsent(any())).thenReturn(true);
        InternalToolPermissionRegisterRequest request = registerRequest();
        request.setReasonCode("  ");

        ToolPermissionPendingData data = service.register(request);

        assertNull(data.reasonCode());
        ArgumentCaptor<ToolPermissionRecord> captor = ArgumentCaptor.forClass(ToolPermissionRecord.class);
        verify(repository).insertIfAbsent(captor.capture());
        assertNull(captor.getValue().reasonCode());
    }

    @Test
    @DisplayName("pending：owner-only + 过期 best-effort 标 expired + 只返回未过期项")
    void listPending_ownerOnlyAndExpireOverdue() {
        Task task = ownedTask(TASK_ID, USER_ID, AGENT_ID, null);
        when(taskMapper.selectById(TASK_ID)).thenReturn(task);
        ToolPermissionRecord pending = record(
                "requested", null, HASH, "pv-1", "run-1", LocalDateTime.now().plusSeconds(30));
        when(repository.listPending(TASK_ID)).thenReturn(List.of(pending));

        List<ToolPermissionPendingData> rows = service.listPending(USER_ID, TASK_ID, "pending");

        assertEquals(1, rows.size());
        assertEquals(REQUEST_ID, rows.get(0).requestId());
        // 旧行 reason_code 为 NULL：读取不报错、原样返回 null（不回填）。
        assertNull(rows.get(0).reasonCode());
        verify(repository).expireOverdue(TASK_ID, ToolPermissionRecord.REASON_TIMEOUT);

        BusinessException badStatus = assertThrows(BusinessException.class,
                () -> service.listPending(USER_ID, TASK_ID, "all"));
        assertEquals(40001, badStatus.getCode());

        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, 2L, AGENT_ID, null));
        BusinessException foreign = assertThrows(BusinessException.class,
                () -> service.listPending(USER_ID, TASK_ID, "pending"));
        assertEquals(40401, foreign.getCode());
    }

    @Test
    @DisplayName("回执：记录不存在 → 404")
    void submit_missing_notFound() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.empty());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));

        assertEquals(40401, ex.getCode());
        verify(pythonClient, never()).submitDecision(anyLong(), any());
    }

    @Test
    @DisplayName("回执：已过期 → 410 且不转发")
    void submit_expired_gone() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("requested", null, HASH, "pv-1", "run-1", LocalDateTime.now().minusSeconds(1))));

        ToolPermissionGoneException ex = assertThrows(ToolPermissionGoneException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));

        assertNotNull(ex.getMessage());
        verify(repository).markExpired(TASK_ID, REQUEST_ID, ToolPermissionRecord.REASON_TIMEOUT);
        verify(pythonClient, never()).submitDecision(anyLong(), any());
    }

    @Test
    @DisplayName("回执：已决且同决定 → 200 幂等，不重复转发")
    void submit_decidedSame_idempotent() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("approved", "allow_once", HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));

        service.submit(USER_ID, TASK_ID, permissionRequest("allow_once"));

        verify(pythonClient, never()).submitDecision(anyLong(), any());
        verify(repository, never()).claim(anyLong(), anyString(), anyString());
    }

    @Test
    @DisplayName("回执：已决且不同决定 → 409")
    void submit_decidedDifferent_conflict() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("denied", "deny", HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));

        assertThrows(ToolPermissionConflictException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));
        verify(pythonClient, never()).submitDecision(anyLong(), any());
    }

    @Test
    @DisplayName("回执：requested → 条件认领 → 转发携带完整绑定 → approved")
    void submit_requested_forwardsFullBinding() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(1);
        when(repository.markDecided(eq(TASK_ID), eq(REQUEST_ID), eq("allow_once"),
                eq("approved"), eq(USER_ID), isNull())).thenReturn(1);

        service.submit(USER_ID, TASK_ID, permissionRequest("allow_once"));

        ArgumentCaptor<ToolPermissionDecisionPayload> captor =
                ArgumentCaptor.forClass(ToolPermissionDecisionPayload.class);
        verify(pythonClient).submitDecision(eq(TASK_ID), captor.capture());
        ToolPermissionDecisionPayload payload = captor.getValue();
        assertEquals(REQUEST_ID, payload.requestId());
        assertEquals("allow_once", payload.decision());
        assertEquals("shell_exec", payload.tool());
        assertEquals(HASH, payload.argsHash());
        assertEquals("pv-1", payload.policyVersion());
        assertEquals("run-1", payload.runId());
        // 批准不写原因码（NULL 不污染 reason_code 列）。
        verify(repository).markDecided(TASK_ID, REQUEST_ID, "allow_once", "approved",
                USER_ID, null);
    }

    @Test
    @DisplayName("回执：deny → denied 状态（语义不变）")
    void submit_deny_marksDenied() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("failed", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "deny")).thenReturn(1);
        when(repository.markDecided(eq(TASK_ID), eq(REQUEST_ID), eq("deny"),
                eq("denied"), eq(USER_ID), eq(ToolPermissionRecord.REASON_USER))).thenReturn(1);

        service.submit(USER_ID, TASK_ID, permissionRequest("deny"));

        // R-03P：用户主动拒绝 → reason_code=user（不再与超时混用）。
        verify(repository).markDecided(TASK_ID, REQUEST_ID, "deny", "denied",
                USER_ID, ToolPermissionRecord.REASON_USER);
    }

    @Test
    @DisplayName("回执：Python 404（已超时）→ 本地 expired + 410，可重试性关闭")
    void submit_python404_marksExpiredGone() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(1);
        org.mockito.Mockito.doThrow(new ToolPermissionForwardException(404, "not found"))
                .when(pythonClient).submitDecision(eq(TASK_ID), any());

        assertThrows(ToolPermissionGoneException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));
        verify(repository).markExpired(TASK_ID, REQUEST_ID, ToolPermissionRecord.REASON_TIMEOUT);
    }

    @Test
    @DisplayName("回执：Python 409（绑定不符）→ failed + 409，可重新拉取后处理")
    void submit_python409_marksFailedConflict() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(1);
        org.mockito.Mockito.doThrow(new ToolPermissionForwardException(409, "conflict"))
                .when(pythonClient).submitDecision(eq(TASK_ID), any());

        assertThrows(ToolPermissionConflictException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));
        verify(repository).markFailed(eq(TASK_ID), eq(REQUEST_ID), eq("allow_once"), anyString());
    }

    @Test
    @DisplayName("回执：转发失败（连不上）→ failed + 50001，原请求保留可重试")
    void submit_transportFailure_retryable() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID)).thenReturn(Optional.of(
                record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(1);
        org.mockito.Mockito.doThrow(new ToolPermissionForwardException(null, "connect failed"))
                .when(pythonClient).submitDecision(eq(TASK_ID), any());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));

        assertEquals(50001, ex.getCode());
        verify(repository).markFailed(eq(TASK_ID), eq(REQUEST_ID), eq("allow_once"), anyString());
        verify(repository, never()).markDecided(anyLong(), anyString(), anyString(), anyString(),
                anyLong(), anyString());
    }

    @Test
    @DisplayName("并发抢输：submitting 同决定 → 幂等返回，不二次转发")
    void submit_claimLost_sameDecision_idempotent() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID))
                .thenReturn(Optional.of(record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))))
                .thenReturn(Optional.of(record("submitting", "allow_once", HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(0);

        service.submit(USER_ID, TASK_ID, permissionRequest("allow_once"));

        verify(pythonClient, never()).submitDecision(anyLong(), any());
    }

    @Test
    @DisplayName("并发抢输：submitting 异决定 → 409")
    void submit_claimLost_differentDecision_conflict() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(ownedTask(TASK_ID, USER_ID, AGENT_ID, null));
        when(repository.find(TASK_ID, REQUEST_ID))
                .thenReturn(Optional.of(record("requested", null, HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))))
                .thenReturn(Optional.of(record("submitting", "deny", HASH, "pv-1", "run-1",
                        LocalDateTime.now().plusSeconds(30))));
        when(repository.claim(TASK_ID, REQUEST_ID, "allow_once")).thenReturn(0);

        assertThrows(ToolPermissionConflictException.class,
                () -> service.submit(USER_ID, TASK_ID, permissionRequest("allow_once")));
        verify(pythonClient, never()).submitDecision(anyLong(), any());
    }

    // ------------------------------------------------------------------
    // helpers
    // ------------------------------------------------------------------

    private static Task ownedTask(long taskId, long userId, long agentId, Long parentTaskId) {
        Task task = new Task();
        task.setId(taskId);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setParentTaskId(parentTaskId);
        task.setIsDeleted(0);
        return task;
    }

    private static TaskRun run(long taskId, String runId) {
        TaskRun run = new TaskRun();
        run.setTaskId(taskId);
        run.setRunId(runId);
        return run;
    }

    private static InternalToolPermissionRegisterRequest registerRequest() {
        InternalToolPermissionRegisterRequest request = new InternalToolPermissionRegisterRequest();
        request.setRequestId(REQUEST_ID);
        request.setTaskId(TASK_ID);
        request.setApprovalTaskId(TASK_ID);
        request.setUserId(USER_ID);
        request.setAgentId(AGENT_ID);
        request.setRunId("run-1");
        request.setTool("shell_exec");
        request.setRisk("exec");
        request.setArgs(Map.of("command", "echo v2a1"));
        request.setArgsHash(HASH);
        request.setPolicyVersion("pv-1");
        request.setWorkspacePath("C:/ws");
        request.setReason("需要确认");
        request.setExpiresIn(120);
        request.setStepOrder(2);
        request.setToolCallId("call-1");
        return request;
    }

    private static TaskPermissionRequest permissionRequest(String decision) {
        TaskPermissionRequest request = new TaskPermissionRequest();
        request.setRequestId(REQUEST_ID);
        request.setDecision(decision);
        return request;
    }

    private static ToolPermissionRecord record(String status,
                                               String decision,
                                               String argsHash,
                                               String policyVersion,
                                               String runId,
                                               LocalDateTime expiresAt) {
        return record(status, decision, argsHash, policyVersion, runId, expiresAt, null);
    }

    private static ToolPermissionRecord record(String status,
                                               String decision,
                                               String argsHash,
                                               String policyVersion,
                                               String runId,
                                               LocalDateTime expiresAt,
                                               String reasonCode) {
        return new ToolPermissionRecord(
                1L,
                REQUEST_ID,
                TASK_ID,
                TASK_ID,
                USER_ID,
                AGENT_ID,
                runId,
                "shell_exec",
                "exec",
                "{\"command\":\"echo v2a1\"}",
                argsHash,
                policyVersion,
                status,
                decision,
                "需要确认",
                reasonCode,
                null,
                "C:/ws",
                2,
                "call-1",
                expiresAt,
                null,
                null);
    }
}