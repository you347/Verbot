package com.verbot.handoff.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.handoff.dto.CallbackTaskHandoffData;
import com.verbot.handoff.dto.CallbackTaskHandoffRequest;
import com.verbot.handoff.dto.CallbackTaskHandoffWriteData;
import com.verbot.handoff.repository.HandoffRepository;
import com.verbot.handoff.repository.HandoffRepository.HandoffRow;
import com.verbot.handoff.repository.HandoffRepository.TaskOwnership;
import com.verbot.handoff.support.CanonicalJson;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.function.Executable;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DuplicateKeyException;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link HandoffService} 单测（不连库；覆盖归属/一致性/大小/敏感/hash/幂等/latest）。
 */
@ExtendWith(MockitoExtension.class)
class HandoffServiceTest {

    private static final long TASK_ID = 1001L;

    private static final long USER_ID = 7L;

    private static final long OTHER_USER_ID = 8L;

    private static final LocalDateTime CREATED_AT = LocalDateTime.of(2026, 12, 2, 10, 0);

    @Mock
    private HandoffRepository repository;

    private HandoffService service;

    @BeforeEach
    void setUp() {
        service = new HandoffService(repository, new ObjectMapper());
    }

    // ---------------------- 写入 happy path ----------------------

    @Test
    @DisplayName("写入：落库 canonical payload + 重算 hash，返回完整字段")
    void write_persistsCanonicalPayloadAndHash() {
        Map<String, Object> payload = payload("run-1", "sess-1", "实现 H1");
        ownTask(USER_ID, false);
        AtomicReference<HandoffRow> inserted = captureInsert();
        when(repository.findById(99L)).thenAnswer(invocation -> rowWithId(inserted.get(), 99L));

        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setRunId("run-1");
        request.setSessionId("sess-1");
        CallbackTaskHandoffWriteData data = service.write(TASK_ID, request);

        assertEquals(99L, data.getId());
        assertEquals(TASK_ID, data.getTaskId());
        assertEquals(USER_ID, data.getUserId());
        assertEquals("run-1", data.getRunId());
        assertEquals("sess-1", data.getSessionId());
        assertEquals(1, data.getContractVersion());
        assertFalse(data.isDuplicate());
        assertEquals(CREATED_AT, data.getCreatedAt());
        assertEquals(CanonicalJson.canonicalize(payload),
                CanonicalJson.canonicalize(data.getPayloadJson()));

        String canonical = CanonicalJson.canonicalize(payload);
        assertEquals(canonical, inserted.get().payloadJson());
        assertEquals(sha256Hex(canonical), inserted.get().handoffHash());
        assertEquals(data.getHandoffHash(), inserted.get().handoffHash());
    }

    @Test
    @DisplayName("写入：run_id/session_id 缺省落空串，不落 NULL")
    void write_absentRunAndSessionStoredAsEmptyString() {
        Map<String, Object> payload = payload(null, null, "缺省 run/session");
        ownTask(USER_ID, false);
        AtomicReference<HandoffRow> inserted = captureInsert();
        when(repository.findById(99L)).thenAnswer(invocation -> rowWithId(inserted.get(), 99L));

        service.write(TASK_ID, request(USER_ID, payload));

        assertEquals("", inserted.get().runId());
        assertEquals("", inserted.get().sessionId());
    }

    @Test
    @DisplayName("写入：超长 run_id/session_id 按空串落库（不截断成半份）")
    void write_overlongIdsStoredAsEmptyString() {
        Map<String, Object> payload = payload("r".repeat(80), "s".repeat(100), "超长 ID");
        ownTask(USER_ID, false);
        AtomicReference<HandoffRow> inserted = captureInsert();
        when(repository.findById(99L)).thenAnswer(invocation -> rowWithId(inserted.get(), 99L));

        service.write(TASK_ID, request(USER_ID, payload));

        assertEquals("", inserted.get().runId());
        assertEquals("", inserted.get().sessionId());
    }

    @Test
    @DisplayName("写入：客户端声明 hash 正确时不报错")
    void write_withMatchingDeclaredHash() {
        Map<String, Object> payload = payload("run-1", "sess-1", "hash 一致");
        ownTask(USER_ID, false);
        captureInsert();
        when(repository.findById(99L)).thenAnswer(invocation ->
                rowWithId(new HandoffRow(null, TASK_ID, USER_ID, "run-1", "sess-1", 1,
                        sha256Hex(CanonicalJson.canonicalize(payload)),
                        CanonicalJson.canonicalize(payload), null), 99L));

        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setHandoffHash(sha256Hex(CanonicalJson.canonicalize(payload)));

        assertEquals(99L, service.write(TASK_ID, request).getId());
    }

    // ---------------------- 幂等 ----------------------

    @Test
    @DisplayName("幂等：同 (task_id, run_id, handoff_hash) 已存在 → duplicate=true，不新增")
    void write_duplicateReturnsExistingRow() {
        Map<String, Object> payload = payload("run-1", "sess-1", "幂等");
        ownTask(USER_ID, false);
        String canonical = CanonicalJson.canonicalize(payload);
        String hash = sha256Hex(canonical);
        HandoffRow existing = new HandoffRow(7L, TASK_ID, USER_ID, "run-1", "sess-1", 1,
                hash, canonical, CREATED_AT);
        when(repository.findByUniqueKey(TASK_ID, "run-1", hash)).thenReturn(existing);

        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setRunId("run-1");
        request.setSessionId("sess-1");
        CallbackTaskHandoffWriteData data = service.write(TASK_ID, request);

        assertEquals(7L, data.getId());
        assertTrue(data.isDuplicate());
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("幂等并发：INSERT 撞唯一键后重读赢家行，duplicate=true")
    void write_duplicateOnInsertRace() {
        Map<String, Object> payload = payload("run-1", "sess-1", "并发幂等");
        ownTask(USER_ID, false);
        String canonical = CanonicalJson.canonicalize(payload);
        String hash = sha256Hex(canonical);
        HandoffRow winner = new HandoffRow(8L, TASK_ID, USER_ID, "run-1", "sess-1", 1,
                hash, canonical, CREATED_AT);
        when(repository.findByUniqueKey(TASK_ID, "run-1", hash)).thenReturn(null, winner);
        when(repository.insert(any())).thenThrow(new DuplicateKeyException("uk_task_handoffs_hash"));

        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setRunId("run-1");
        CallbackTaskHandoffWriteData data = service.write(TASK_ID, request);

        assertEquals(8L, data.getId());
        assertTrue(data.isDuplicate());
    }

    // ---------------------- 归属 404 ----------------------

    @Test
    @DisplayName("越权：user_id 与任务归属不一致 → 404，且不写库/不查幂等")
    void write_userMismatch_returnsNotFound() {
        ownTask(OTHER_USER_ID, false);

        assertBiz(40401, () -> service.write(TASK_ID, request(USER_ID, payload(null, null, "x"))));
        verify(repository, never()).insert(any());
        verify(repository, never()).findByUniqueKey(anyLong(), anyString(), anyString());
    }

    @Test
    @DisplayName("越权：任务不存在 → 404")
    void write_missingTask_returnsNotFound() {
        when(repository.findTaskOwnership(TASK_ID)).thenReturn(null);
        assertBiz(40401, () -> service.write(TASK_ID, request(USER_ID, payload(null, null, "x"))));
    }

    @Test
    @DisplayName("越权：任务已软删除 → 404")
    void write_deletedTask_returnsNotFound() {
        ownTask(USER_ID, true);
        assertBiz(40401, () -> service.write(TASK_ID, request(USER_ID, payload(null, null, "x"))));
    }

    // ---------------------- 400 校验 ----------------------

    @Test
    @DisplayName("缺参：user_id 为空 → 400")
    void write_missingUserId_returnsBadRequest() {
        assertBiz(40001, () -> service.write(TASK_ID, request(null, payload(null, null, "x"))));
    }

    @Test
    @DisplayName("缺参：payload_json 为空 → 400")
    void write_missingPayload_returnsBadRequest() {
        assertBiz(40001, () -> service.write(TASK_ID, request(USER_ID, null)));
    }

    @Test
    @DisplayName("contract_version：信封=2 → 400")
    void write_unsupportedEnvelopeVersion_returnsBadRequest() {
        ownTask(USER_ID, false);
        CallbackTaskHandoffRequest request = request(USER_ID, payload(null, null, "x"));
        request.setContractVersion(2);
        assertBiz(40001, () -> service.write(TASK_ID, request));
    }

    @Test
    @DisplayName("contract_version：payload=2 → 400")
    void write_unsupportedPayloadVersion_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "x");
        payload.put("contract_version", 2);
        assertBiz(40001, () -> service.write(TASK_ID, request(USER_ID, payload)));
    }

    @Test
    @DisplayName("contract_version：信封与 payload 不一致 → 400")
    void write_versionMismatch_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "x");
        payload.put("contract_version", 1);
        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setContractVersion(2);
        assertBiz(40001, () -> service.write(TASK_ID, request));
    }

    @Test
    @DisplayName("task_id：payload 与路径不一致 → 400")
    void write_payloadTaskIdMismatch_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "x");
        payload.put("task_id", 9999);
        assertBiz(40001, () -> service.write(TASK_ID, request(USER_ID, payload)));
    }

    @Test
    @DisplayName("task_id：payload 缺失 → 400")
    void write_payloadTaskIdMissing_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "x");
        payload.remove("task_id");
        assertBiz(40001, () -> service.write(TASK_ID, request(USER_ID, payload)));
    }

    @Test
    @DisplayName("run_id：信封与 payload 不一致 → 400")
    void write_runIdMismatch_returnsBadRequest() {
        ownTask(USER_ID, false);
        CallbackTaskHandoffRequest request = request(USER_ID, payload("run-payload", null, "x"));
        request.setRunId("run-envelope");
        assertBiz(40001, () -> service.write(TASK_ID, request));
    }

    @Test
    @DisplayName("session_id：信封与 payload 不一致 → 400")
    void write_sessionIdMismatch_returnsBadRequest() {
        ownTask(USER_ID, false);
        CallbackTaskHandoffRequest request = request(USER_ID, payload(null, "sess-payload", "x"));
        request.setSessionId("sess-envelope");
        assertBiz(40001, () -> service.write(TASK_ID, request));
    }

    @Test
    @DisplayName("大小：canonical 超过 16384 字节 → 400，不截断/不落库")
    void write_oversizePayload_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "x".repeat(17000));
        assertBiz(40001, () -> service.write(TASK_ID, request(USER_ID, payload)));
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("敏感：Bearer 命中 → 400，不落库且错误信息不回显密钥值")
    void write_sensitivePayload_returnsBadRequest() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "Authorization: Bearer abcdefghijklmnop");
        BusinessException error = assertBiz(40001,
                () -> service.write(TASK_ID, request(USER_ID, payload)));
        assertFalse(error.getMessage().contains("abcdefghijklmnop"));
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("hash：客户端声明值与重算值不一致 → 400")
    void write_hashMismatch_returnsBadRequest() {
        ownTask(USER_ID, false);
        CallbackTaskHandoffRequest request = request(USER_ID, payload(null, null, "x"));
        request.setHandoffHash("0".repeat(64));
        assertBiz(40001, () -> service.write(TASK_ID, request));
        verify(repository, never()).insert(any());
    }

    // ---------------------- 读取 latest ----------------------

    @Test
    @DisplayName("latest：按 run_id 过滤时透传 run_id，只读不写")
    void latest_withRunFilter() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload("run-A", "sess-1", "最新");
        HandoffRow row = new HandoffRow(5L, TASK_ID, USER_ID, "run-A", "sess-1", 1,
                sha256Hex(CanonicalJson.canonicalize(payload)),
                CanonicalJson.canonicalize(payload), CREATED_AT);
        when(repository.findLatest(TASK_ID, USER_ID, "run-A")).thenReturn(row);

        CallbackTaskHandoffData data = service.latest(TASK_ID, USER_ID, "run-A");

        assertEquals(5L, data.getId());
        assertEquals("run-A", data.getRunId());
        assertEquals(CanonicalJson.canonicalize(payload),
                CanonicalJson.canonicalize(data.getPayloadJson()));
        verify(repository).findLatest(TASK_ID, USER_ID, "run-A");
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("latest：缺省 run_id → 任务全部 run 中取最新（传 null）")
    void latest_withoutRunFilter() {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload("run-A", "sess-1", "最新");
        HandoffRow row = new HandoffRow(5L, TASK_ID, USER_ID, "run-A", "sess-1", 1,
                sha256Hex(CanonicalJson.canonicalize(payload)),
                CanonicalJson.canonicalize(payload), CREATED_AT);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(row);

        assertEquals(5L, service.latest(TASK_ID, USER_ID, "  ").getId());
        verify(repository).findLatest(TASK_ID, USER_ID, null);
    }

    @Test
    @DisplayName("latest：不存在 → 404，不伪造空契约")
    void latest_missing_returnsNotFound() {
        ownTask(USER_ID, false);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(null);
        assertBiz(40401, () -> service.latest(TASK_ID, USER_ID, null));
    }

    @Test
    @DisplayName("latest：越权 → 404")
    void latest_userMismatch_returnsNotFound() {
        ownTask(OTHER_USER_ID, false);
        assertBiz(40401, () -> service.latest(TASK_ID, USER_ID, null));
    }

    @Test
    @DisplayName("latest：user_id 为空 → 400")
    void latest_missingUserId_returnsBadRequest() {
        assertBiz(40001, () -> service.latest(TASK_ID, null, null));
    }

    @Test
    @DisplayName("latest：payload 超过 16384 字节读取上限 → 400，不截断")
    void latest_oversizePayload_returnsBadRequest() {
        ownTask(USER_ID, false);
        String oversize = "{\"goal\":\"" + "x".repeat(17000) + "\"}";
        HandoffRow row = new HandoffRow(5L, TASK_ID, USER_ID, "", "", 1,
                "0".repeat(64), oversize, CREATED_AT);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(row);
        assertBiz(40001, () -> service.latest(TASK_ID, USER_ID, null));
    }

    // ---------------------- 夹具 ----------------------

    private void ownTask(long userId, boolean deleted) {
        when(repository.findTaskOwnership(TASK_ID)).thenReturn(new TaskOwnership(userId, deleted));
    }

    private AtomicReference<HandoffRow> captureInsert() {
        AtomicReference<HandoffRow> inserted = new AtomicReference<>();
        when(repository.insert(any())).thenAnswer(invocation -> {
            inserted.set(invocation.getArgument(0));
            return 99L;
        });
        return inserted;
    }

    private static HandoffRow rowWithId(HandoffRow row, long id) {
        return new HandoffRow(id, row.taskId(), row.userId(), row.runId(), row.sessionId(),
                row.contractVersion(), row.handoffHash(), row.payloadJson(), CREATED_AT);
    }

    private static CallbackTaskHandoffRequest request(Long userId, Map<String, Object> payload) {
        CallbackTaskHandoffRequest request = new CallbackTaskHandoffRequest();
        request.setUserId(userId);
        request.setContractVersion(1);
        request.setPayloadJson(payload);
        return request;
    }

    private static Map<String, Object> payload(String runId, String sessionId, String goal) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("contract_version", 1);
        payload.put("task_id", TASK_ID);
        payload.put("run_id", runId);
        payload.put("session_id", sessionId);
        payload.put("stage", "waiting_input");
        payload.put("goal", goal);
        payload.put("acceptance", List.of("hash 稳定"));
        payload.put("hard_constraints", List.of("不修改既有包"));
        payload.put("done", List.of(Map.of("key", "s1", "summary", "写测试",
                "evidence_ref", "task_step:1")));
        payload.put("undone", List.of());
        payload.put("refuted", List.of());
        payload.put("debt", Map.of("ratio", 0.25, "open_omissions", 0, "recipe_hash", ""));
        payload.put("next_action", "跑定向测试");
        payload.put("source_refs", List.of("task_step:1"));
        payload.put("created_at", "2026-12-02T10:00:00Z");
        return payload;
    }

    private static BusinessException assertBiz(int expectedCode, Executable executable) {
        BusinessException error = assertThrows(BusinessException.class, executable);
        assertEquals(expectedCode, error.getCode());
        return error;
    }

    private static String sha256Hex(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte value : digest) {
                hex.append(Character.forDigit((value >> 4) & 0xF, 16));
                hex.append(Character.forDigit(value & 0xF, 16));
            }
            return hex.toString();
        } catch (Exception ex) {
            throw new IllegalStateException(ex);
        }
    }
}
