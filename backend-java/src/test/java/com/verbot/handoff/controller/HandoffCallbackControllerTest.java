package com.verbot.handoff.controller;

import com.verbot.common.exception.GlobalExceptionHandler;
import com.verbot.handoff.dto.CallbackTaskHandoffRequest;
import com.verbot.handoff.repository.HandoffRepository;
import com.verbot.handoff.repository.HandoffRepository.HandoffRow;
import com.verbot.handoff.repository.HandoffRepository.TaskOwnership;
import com.verbot.handoff.service.HandoffService;
import com.verbot.handoff.support.CanonicalJson;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.MediaType;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 交接契约 HTTP 路由与状态码测试（MockMvc + 真实 Service + mock Repository）。
 *
 * <p>覆盖契约 {@code CallbackTaskHandoffRequest/Data/WriteData} 的字段名、400/404 映射、
 * 幂等 duplicate 与 latest 的 run_id 过滤；真实 INSERT/SELECT 由 RealDb 测试兜底。</p>
 */
@ExtendWith(MockitoExtension.class)
class HandoffCallbackControllerTest {

    private static final long TASK_ID = 1001L;

    private static final long USER_ID = 7L;

    private static final LocalDateTime CREATED_AT = LocalDateTime.of(2026, 12, 2, 10, 0);

    @Mock
    private HandoffRepository repository;

    private MockMvc mockMvc;

    private JsonMapper jsonMapper;

    @BeforeEach
    void setUp() {
        jsonMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        mockMvc = MockMvcBuilders
                .standaloneSetup(new HandoffCallbackController(
                        new HandoffService(repository, jsonMapper)))
                .setControllerAdvice(new GlobalExceptionHandler())
                .setValidator(validator)
                .setMessageConverters(new JacksonJsonHttpMessageConverter(jsonMapper))
                .build();
    }

    // ---------------------- POST ----------------------

    @Test
    @DisplayName("POST：200 + 完整字段 + payload_json 为对象 + duplicate=false")
    void post_returnsWriteData() throws Exception {
        Map<String, Object> payload = payload("run-1", "sess-1", "实现 H1");
        ownTask(USER_ID, false);
        AtomicReference<HandoffRow> inserted = captureInsert();
        when(repository.findById(99L)).thenAnswer(invocation -> rowWithId(inserted.get(), 99L));

        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setRunId("run-1");
        request.setSessionId("sess-1");

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(request)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(99))
                .andExpect(jsonPath("$.data.task_id").value(TASK_ID))
                .andExpect(jsonPath("$.data.user_id").value(USER_ID))
                .andExpect(jsonPath("$.data.run_id").value("run-1"))
                .andExpect(jsonPath("$.data.session_id").value("sess-1"))
                .andExpect(jsonPath("$.data.contract_version").value(1))
                .andExpect(jsonPath("$.data.handoff_hash").isNotEmpty())
                .andExpect(jsonPath("$.data.payload_json.goal").value("实现 H1"))
                .andExpect(jsonPath("$.data.duplicate").value(false));
    }

    @Test
    @DisplayName("POST：缺 user_id → 400（40001），不写库")
    void post_missingUserId_returns400() throws Exception {
        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"contract_version\":1,\"payload_json\":"
                                + jsonMapper.writeValueAsString(payload(null, null, "缺 user")) + "}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("POST：缺 payload_json → 400（40001）")
    void post_missingPayload_returns400() throws Exception {
        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"user_id\":7,\"contract_version\":1}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("POST：任务不属于该 user → 404（40401），不枚举")
    void post_userMismatch_returns404() throws Exception {
        ownTask(USER_ID + 1, false);

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                request(USER_ID, payload(null, null, "越权")))))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("POST：payload.task_id 与路径不一致 → 400（40001）")
    void post_payloadTaskIdMismatch_returns400() throws Exception {
        ownTask(USER_ID, false);
        Map<String, Object> payload = payload(null, null, "task 不一致");
        payload.put("task_id", 9999);

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(request(USER_ID, payload))))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("POST：payload 超过 16384 字节 → 400（40001）")
    void post_oversize_returns400() throws Exception {
        ownTask(USER_ID, false);

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                request(USER_ID, payload(null, null, "x".repeat(17000))))))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
        verify(repository, never()).insert(any());
    }

    @Test
    @DisplayName("POST：敏感信息命中 → 400（40001），不回显密钥")
    void post_sensitive_returns400() throws Exception {
        ownTask(USER_ID, false);

        String body = jsonMapper.writeValueAsString(request(USER_ID,
                payload(null, null, "Authorization: Bearer abcdefghijklmnop")));
        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001))
                .andExpect(jsonPath("$.message").value(
                        org.hamcrest.Matchers.not(org.hamcrest.Matchers.containsString(
                                "abcdefghijklmnop"))));
    }

    @Test
    @DisplayName("POST：客户端 handoff_hash 不一致 → 400（40001）")
    void post_hashMismatch_returns400() throws Exception {
        ownTask(USER_ID, false);
        CallbackTaskHandoffRequest request = request(USER_ID, payload(null, null, "hash 不一致"));
        request.setHandoffHash("0".repeat(64));

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(request)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("POST：幂等命中 → 200 + duplicate=true + 已有 id")
    void post_duplicate_returns200WithDuplicateFlag() throws Exception {
        Map<String, Object> payload = payload("run-1", "sess-1", "幂等");
        ownTask(USER_ID, false);
        String canonical = CanonicalJson.canonicalize(payload);
        HandoffRow existing = new HandoffRow(7L, TASK_ID, USER_ID, "run-1", "sess-1", 1,
                sha256Hex(canonical), canonical, CREATED_AT);
        when(repository.findByUniqueKey(TASK_ID, "run-1", sha256Hex(canonical)))
                .thenReturn(existing);
        CallbackTaskHandoffRequest request = request(USER_ID, payload);
        request.setRunId("run-1");
        request.setSessionId("sess-1");

        mockMvc.perform(post("/api/v1/callback/tasks/{task_id}/handoffs", TASK_ID)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(request)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.id").value(7))
                .andExpect(jsonPath("$.data.duplicate").value(true));
        verify(repository, never()).insert(any());
    }

    // ---------------------- GET latest ----------------------

    @Test
    @DisplayName("GET latest：200 + 完整字段")
    void getLatest_returnsData() throws Exception {
        Map<String, Object> payload = payload("run-A", "sess-1", "最新契约");
        ownTask(USER_ID, false);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(
                new HandoffRow(5L, TASK_ID, USER_ID, "run-A", "sess-1", 1,
                        sha256Hex(CanonicalJson.canonicalize(payload)),
                        CanonicalJson.canonicalize(payload), CREATED_AT));

        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", String.valueOf(USER_ID)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(5))
                .andExpect(jsonPath("$.data.run_id").value("run-A"))
                .andExpect(jsonPath("$.data.payload_json.goal").value("最新契约"));
    }

    @Test
    @DisplayName("GET latest：缺 user_id → 400（40001）")
    void getLatest_missingUserId_returns400() throws Exception {
        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("GET latest：user_id 非数字 → 400（40001），不落到 500")
    void getLatest_invalidUserId_returns400() throws Exception {
        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", "abc"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("GET latest：不存在 → 404（40401），不伪造空契约")
    void getLatest_missing_returns404() throws Exception {
        ownTask(USER_ID, false);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(null);

        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", String.valueOf(USER_ID)))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));
    }

    @Test
    @DisplayName("GET latest：提供 run_id 时只在该 run 内取最新")
    void getLatest_runFilterIsPassedThrough() throws Exception {
        Map<String, Object> payload = payload("run-A", "sess-1", "run A");
        ownTask(USER_ID, false);
        when(repository.findLatest(TASK_ID, USER_ID, "run-A")).thenReturn(
                new HandoffRow(5L, TASK_ID, USER_ID, "run-A", "sess-1", 1,
                        sha256Hex(CanonicalJson.canonicalize(payload)),
                        CanonicalJson.canonicalize(payload), CREATED_AT));

        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", String.valueOf(USER_ID))
                        .param("run_id", "run-A"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.run_id").value("run-A"));

        verify(repository).findLatest(TASK_ID, USER_ID, "run-A");
    }

    @Test
    @DisplayName("GET latest：payload 超过读取上限 → 400（40001），不截断")
    void getLatest_oversize_returns400() throws Exception {
        ownTask(USER_ID, false);
        when(repository.findLatest(TASK_ID, USER_ID, null)).thenReturn(
                new HandoffRow(5L, TASK_ID, USER_ID, "", "", 1, "0".repeat(64),
                        "{\"goal\":\"" + "x".repeat(17000) + "\"}", CREATED_AT));

        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", String.valueOf(USER_ID)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value(40001));
    }

    @Test
    @DisplayName("GET latest：越权 → 404（40401）")
    void getLatest_userMismatch_returns404() throws Exception {
        ownTask(USER_ID + 1, false);

        mockMvc.perform(get("/api/v1/callback/tasks/{task_id}/handoffs/latest", TASK_ID)
                        .param("user_id", String.valueOf(USER_ID)))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(40401));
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
        payload.put("done", List.of());
        payload.put("undone", List.of());
        payload.put("refuted", List.of());
        payload.put("debt", Map.of("ratio", 0.25, "open_omissions", 0, "recipe_hash", ""));
        payload.put("next_action", "跑定向测试");
        payload.put("source_refs", List.of("task_step:1"));
        payload.put("created_at", "2026-12-02T10:00:00Z");
        return payload;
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
