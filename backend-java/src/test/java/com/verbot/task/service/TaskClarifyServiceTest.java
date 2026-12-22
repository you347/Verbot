package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.ClarifyResumeRequest;
import com.verbot.task.dto.response.ClarifyResumeData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * SE-6B 动作 3 / V-5 澄清续跑转发单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖：转发请求体正确（session_id 回填 + 字段原样）、归属校验 40401、幂等透传
 * （幂等在 Python 的 {@code clarify:resume:{token}} SETNX，Java 只转发）、
 * 上游 HTTP 状态 → 冻结业务码（409 → 40901 / 404 → 40401 / 400 → 40001 / 其余 50001）。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskClarifyServiceTest {

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private ClarifyPythonClient clarifyPythonClient;

    private TaskClarifyService service() {
        return new TaskClarifyService(taskMapper, clarifyPythonClient);
    }

    private static Task ownedTask(long id, long userId, String sessionId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setSessionId(sessionId);
        task.setIsDeleted(0);
        return task;
    }

    private static ClarifyResumeRequest request() {
        ClarifyResumeRequest request = new ClarifyResumeRequest();
        request.setResumeToken("  clr-12-r1-abcdef  ");
        request.setSlotPatch(Map.of("target_dir", "D:/work"));
        request.setOtherText("另外加一份周报");
        request.setSkip(Boolean.FALSE);
        return request;
    }

    @Test
    @DisplayName("转发：session_id 从 tasks 行回填，resume_token 去空白，其余字段原样下发 Python")
    void submitClarify_forwardsPayload() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1"));
        ClarifyResumeData expected = new ClarifyResumeData(Boolean.TRUE, 1, List.of("另外加一份周报"));
        when(clarifyPythonClient.submitClarify(eq(12L), any())).thenReturn(expected);

        ClarifyResumeData actual = service().submitClarify(1L, 12L, request());

        assertSame(expected, actual);
        verify(clarifyPythonClient).submitClarify(eq(12L), argThat(payload ->
                "clr-12-r1-abcdef".equals(payload.resumeToken())
                        && "sess-1".equals(payload.sessionId())
                        && "D:/work".equals(payload.slotPatch().get("target_dir"))
                        && "另外加一份周报".equals(payload.otherText())
                        && !payload.skip()));
    }

    @Test
    @DisplayName("转发：历史任务 session_id 为空时传空串（Python 按 legacy 规则拼 thread_id）")
    void submitClarify_legacyTaskSendsEmptySessionId() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, null));
        when(clarifyPythonClient.submitClarify(eq(12L), any()))
                .thenReturn(new ClarifyResumeData(Boolean.TRUE, 2, null));

        service().submitClarify(1L, 12L, request());

        verify(clarifyPythonClient).submitClarify(eq(12L), argThat(payload -> "".equals(payload.sessionId())));
    }

    @Test
    @DisplayName("skip 透传：skip=true 原样下发")
    void submitClarify_forwardsSkip() {
        ClarifyResumeRequest request = new ClarifyResumeRequest();
        request.setResumeToken("clr-1");
        request.setSkip(Boolean.TRUE);
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1"));
        when(clarifyPythonClient.submitClarify(eq(12L), any()))
                .thenReturn(new ClarifyResumeData(Boolean.TRUE, 1, null));

        service().submitClarify(1L, 12L, request);

        verify(clarifyPythonClient).submitClarify(eq(12L),
                argThat(ClarifyPythonClient.ClarifyPayload::skip));
    }

    @Test
    @DisplayName("归属校验：任务不存在 / 非本人 → 40401，且不调 Python")
    void submitClarify_notOwned_throws404() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().submitClarify(1L, 99L, request()));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(clarifyPythonClient, never()).submitClarify(anyLong(), any());
    }

    @Test
    @DisplayName("幂等透传：同 resume_token 连发两次都由 Python 判幂等，Java 只转发两次且返回首次结果")
    void submitClarify_sameTokenForwardsTwice() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1"));
        ClarifyResumeData first = new ClarifyResumeData(Boolean.TRUE, 1, null);
        when(clarifyPythonClient.submitClarify(eq(12L), any())).thenReturn(first);

        ClarifyResumeData one = service().submitClarify(1L, 12L, request());
        ClarifyResumeData two = service().submitClarify(1L, 12L, request());

        assertEquals(one.getCardVersion(), two.getCardVersion());
        assertEquals(Integer.valueOf(1), two.getCardVersion());
        verify(clarifyPythonClient, times(2)).submitClarify(eq(12L), any());
    }

    @Test
    @DisplayName("上游未返回 data 时不返回 null（ok=true 兜底，避免前端空指针）")
    void submitClarify_nullDataFallsBack() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1"));
        when(clarifyPythonClient.submitClarify(eq(12L), any())).thenReturn(null);

        ClarifyResumeData data = service().submitClarify(1L, 12L, request());

        assertNotNull(data);
        assertTrue(data.getOk());
    }

    @Test
    @DisplayName("错误码映射：409 → 40901（HTTP 409）、404 → 40401、400 → 40001、其余 → 50001")
    void upstreamStatusMapsToFrozenCodes() {
        assertEquals(ResultCode.ACCOUNT_EXISTS.getCode(), HttpClarifyPythonClient.mapUpstreamError(409).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(), HttpClarifyPythonClient.mapUpstreamError(404).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), HttpClarifyPythonClient.mapUpstreamError(400).getCode());
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), HttpClarifyPythonClient.mapUpstreamError(503).getCode());
        // 冻结码表不动：40901 数值仍是既有 40901（未新增码值）
        assertEquals(40901, ResultCode.ACCOUNT_EXISTS.getCode());
    }

    @Test
    @DisplayName("wire 命名：转发请求体走 snake_case（resume_token / session_id / slot_patch / other_text / skip）")
    void payloadSerializesSnakeCase() {
        ObjectMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        ClarifyPythonClient.ClarifyPayload payload = new ClarifyPythonClient.ClarifyPayload(
                "clr-1", "sess-1", Map.of("target_dir", "D:/work"), "补充", true);

        String json = mapper.writeValueAsString(payload);

        assertTrue(json.contains("\"resume_token\":\"clr-1\""), json);
        assertTrue(json.contains("\"session_id\":\"sess-1\""), json);
        assertTrue(json.contains("\"slot_patch\":{"), json);
        assertTrue(json.contains("\"other_text\":\"补充\""), json);
        assertTrue(json.contains("\"skip\":true"), json);
    }

    @Test
    @DisplayName("wire 命名：响应体走 snake_case（ok / card_version / new_intents）")
    void responseDataSerializesSnakeCase() {
        ObjectMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();

        String json = mapper.writeValueAsString(
                new ClarifyResumeData(Boolean.TRUE, 2, List.of("另外加一份周报")));

        assertTrue(json.contains("\"ok\":true"), json);
        assertTrue(json.contains("\"card_version\":2"), json);
        assertTrue(json.contains("\"new_intents\":["), json);
    }

    private static ClarifyResumeRequest switchRequest(String slotValue, String otherText) {
        ClarifyResumeRequest req = new ClarifyResumeRequest();
        req.setResumeToken("clr-plan-1");
        if (slotValue != null) {
            req.setSlotPatch(Map.of("plan_mode_blocked", slotValue));
        }
        req.setOtherText(otherText);
        req.setSkip(Boolean.FALSE);
        return req;
    }

    @Test
    @DisplayName("Plan 确认识别：确认执行/切回执行模式等正例；否定与普通澄清不触发")
    void confirmsExecution_matrix() {
        assertTrue(TaskClarifyService.confirmsExecution(switchRequest("确认执行", null)));
        assertTrue(TaskClarifyService.confirmsExecution(switchRequest("切回执行模式，继续按计划写入", null)));
        assertTrue(TaskClarifyService.confirmsExecution(switchRequest(null, "切回执行模式，继续按计划执行")));
        assertFalse(TaskClarifyService.confirmsExecution(switchRequest("本轮就停在调研与计划，不写入", null)));
        assertFalse(TaskClarifyService.confirmsExecution(switchRequest("先看计划再定", null)));
        assertFalse(TaskClarifyService.confirmsExecution(switchRequest(null, "把报告改成英文")));
        assertFalse(TaskClarifyService.confirmsExecution(switchRequest("暂不切换执行模式", null)));
    }

    @Test
    @DisplayName("Plan 任务收到确认执行作答：先切回 Goal（DB + Python 覆盖），再转发澄清续跑")
    void submitClarify_planTaskConfirmed_switchesToGoal() {
        Task plan = ownedTask(12L, 1L, "sess-1");
        plan.setCommandMode("plan");
        when(taskMapper.selectOne(any())).thenReturn(plan);
        when(taskMapper.update(any(), any())).thenReturn(1);
        ClarifyResumeData expected = new ClarifyResumeData(Boolean.TRUE, 1, null);
        when(clarifyPythonClient.submitClarify(eq(12L), any())).thenReturn(expected);

        ClarifyResumeData actual = service().submitClarify(
                1L, 12L, switchRequest("确认执行", null));

        assertSame(expected, actual);
        verify(clarifyPythonClient).switchTaskMode(12L, "goal");
        verify(clarifyPythonClient).submitClarify(eq(12L), any());
    }

    @Test
    @DisplayName("已为 Goal 的任务收到确认措辞不重复切换（只转发澄清）")
    void submitClarify_goalTaskConfirmed_noSwitch() {
        Task goal = ownedTask(12L, 1L, "sess-1");
        goal.setCommandMode("goal");
        when(taskMapper.selectOne(any())).thenReturn(goal);
        when(clarifyPythonClient.submitClarify(eq(12L), any()))
                .thenReturn(new ClarifyResumeData(Boolean.TRUE, 1, null));

        service().submitClarify(1L, 12L, switchRequest("确认执行", null));

        verify(clarifyPythonClient, never()).switchTaskMode(anyLong(), any());
    }

    @Test
    @DisplayName("Plan→Goal 切换下发 Python 失败：回滚 DB 模式并向上抛错（不假成功）")
    void submitClarify_switchFailure_revertsDbMode() {
        Task plan = ownedTask(12L, 1L, "sess-1");
        plan.setCommandMode("plan");
        when(taskMapper.selectOne(any())).thenReturn(plan);
        when(taskMapper.update(any(), any())).thenReturn(1);
        org.mockito.Mockito.doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "redis down"))
                .when(clarifyPythonClient).switchTaskMode(12L, "goal");

        assertThrows(BusinessException.class,
                () -> service().submitClarify(1L, 12L, switchRequest("确认执行", null)));

        verify(taskMapper, times(2)).update(any(), any());
        verify(clarifyPythonClient, never()).submitClarify(anyLong(), any());
    }
}
