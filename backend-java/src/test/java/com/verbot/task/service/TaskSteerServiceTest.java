package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.SteerRequest;
import com.verbot.task.dto.response.SteerResponse;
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
 * SE-7B 动作 2 / V-10 运行中插话转发单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖：转发请求体正确（session_id 回填 + 字段原样 + text 去空白）、归属校验 40401、
 * 非运行态 40901（与 SE-7F {@code SESSION_BLOCKING} 同口径）、accepted/pending/reason 透传、
 * 幂等透传（幂等在 Python 的 {@code steer:{task_id}:{client_message_id}} SETNX）、
 * payload.text 空 40001、wire snake_case。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskSteerServiceTest {

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private SteerPythonClient steerPythonClient;

    private TaskSteerService service() {
        return new TaskSteerService(taskMapper, steerPythonClient);
    }

    private static Task ownedTask(long id, long userId, String sessionId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setSessionId(sessionId);
        task.setStatus(status);
        task.setIsDeleted(0);
        return task;
    }

    private static SteerRequest request() {
        SteerRequest request = new SteerRequest();
        request.setClientMessageId("  cm-12-1  ");
        request.setQueueId("q-1");
        request.setVersion(3);
        request.setPayload(Map.of("text", "  改用周报格式  ", "workspace", "D:/work"));
        return request;
    }

    @Test
    @DisplayName("转发：session_id 从 tasks 行回填，client_message_id/text 去空白，queue_id/version/payload 原样")
    void submitSteer_forwardsPayload() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", "executing"));
        SteerResponse expected = new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.FALSE, null, null);
        when(steerPythonClient.submitSteer(eq(12L), any())).thenReturn(expected);

        SteerResponse actual = service().submitSteer(1L, 12L, request());

        assertSame(expected, actual);
        verify(steerPythonClient).submitSteer(eq(12L), argThat(payload ->
                "cm-12-1".equals(payload.clientMessageId())
                        && "q-1".equals(payload.queueId())
                        && Integer.valueOf(3).equals(payload.version())
                        && "sess-1".equals(payload.sessionId())
                        && "改用周报格式".equals(payload.payload().get("text"))
                        && "D:/work".equals(payload.payload().get("workspace"))));
    }

    @Test
    @DisplayName("运行态口径：planning/executing/retrying 接受")
    void submitSteer_acceptsRunningStatuses() {
        for (String status : new String[]{"planning", "executing", "retrying"}) {
            when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", status));
            when(steerPythonClient.submitSteer(eq(12L), any()))
                    .thenReturn(new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.FALSE, null, null));

            SteerResponse data = service().submitSteer(1L, 12L, request());

            assertTrue(data.getAccepted(), status);
        }
    }

    @Test
    @DisplayName("非运行态（waiting_input/done/error/cancelled）→ 40901，且不调 Python")
    void submitSteer_nonRunning_throws409() {
        for (String status : new String[]{"waiting_input", "done", "error", "cancelled"}) {
            when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", status));

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service().submitSteer(1L, 12L, request()), status);

            assertEquals(ResultCode.ACCOUNT_EXISTS.getCode(), ex.getCode());
        }
        verify(steerPythonClient, never()).submitSteer(anyLong(), any());
    }

    @Test
    @DisplayName("归属校验：任务不存在 / 非本人 → 40401，且不调 Python")
    void submitSteer_notOwned_throws404() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().submitSteer(1L, 99L, request()));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(steerPythonClient, never()).submitSteer(anyLong(), any());
    }

    @Test
    @DisplayName("透传：maxSteer 超限的 accepted=false/reason 与临界区 pending=true 原样返回")
    void submitSteer_passesThroughRejectionAndPending() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", "executing"));
        SteerResponse rejected = new SteerResponse(Boolean.TRUE, Boolean.FALSE, null, "建议新建任务", null);
        when(steerPythonClient.submitSteer(eq(12L), any())).thenReturn(rejected);

        SteerResponse data = service().submitSteer(1L, 12L, request());

        assertSame(rejected, data);
        assertFalse(data.getAccepted());
        assertEquals("建议新建任务", data.getReason());

        SteerResponse pending = new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.TRUE, null, null);
        when(steerPythonClient.submitSteer(eq(12L), any())).thenReturn(pending);

        SteerResponse data2 = service().submitSteer(1L, 12L, request());

        assertSame(pending, data2);
        assertEquals(Boolean.TRUE, data2.getPending());
    }

    @Test
    @DisplayName("幂等透传：同 client_message_id 连发两次都由 Python 判幂等，Java 只转发两次")
    void submitSteer_sameClientMessageIdForwardsTwice() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", "executing"));
        SteerResponse first = new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.FALSE, null, 2);
        when(steerPythonClient.submitSteer(eq(12L), any())).thenReturn(first);

        SteerResponse one = service().submitSteer(1L, 12L, request());
        SteerResponse two = service().submitSteer(1L, 12L, request());

        assertEquals(one.getAtStep(), two.getAtStep());
        assertEquals(Integer.valueOf(2), two.getAtStep());
        verify(steerPythonClient, times(2)).submitSteer(eq(12L), any());
    }

    @Test
    @DisplayName("payload.text 为空 → 40001，且不调 Python")
    void submitSteer_blankText_throws400() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", "executing"));
        SteerRequest request = request();
        request.setPayload(Map.of("text", "   "));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().submitSteer(1L, 12L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(steerPythonClient, never()).submitSteer(anyLong(), any());
    }

    @Test
    @DisplayName("上游未返回 data 时不伪造成功（ok=false / accepted=false）")
    void submitSteer_nullDataDoesNotFakeSuccess() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, "sess-1", "executing"));
        when(steerPythonClient.submitSteer(eq(12L), any())).thenReturn(null);

        SteerResponse data = service().submitSteer(1L, 12L, request());

        assertNotNull(data);
        assertEquals(Boolean.FALSE, data.getOk());
        assertEquals(Boolean.FALSE, data.getAccepted());
        assertNotNull(data.getReason());
    }

    @Test
    @DisplayName("历史任务 session_id 为空时传空串（Python 按 legacy 规则定位 thread）")
    void submitSteer_legacyTaskSendsEmptySessionId() {
        when(taskMapper.selectOne(any())).thenReturn(ownedTask(12L, 1L, null, "executing"));
        when(steerPythonClient.submitSteer(eq(12L), any()))
                .thenReturn(new SteerResponse(Boolean.TRUE, Boolean.TRUE, null, null, null));

        service().submitSteer(1L, 12L, request());

        verify(steerPythonClient).submitSteer(eq(12L), argThat(payload -> "".equals(payload.sessionId())));
    }

    @Test
    @DisplayName("wire 命名：请求体 snake_case（client_message_id / queue_id / session_id）")
    void requestPayloadSerializesSnakeCase() {
        ObjectMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        SteerPythonClient.SteerPayload payload = new SteerPythonClient.SteerPayload(
                "cm-1", "q-1", 2, "sess-1", Map.of("text", "改用周报格式"));

        String json = mapper.writeValueAsString(payload);

        assertTrue(json.contains("\"client_message_id\":\"cm-1\""), json);
        assertTrue(json.contains("\"queue_id\":\"q-1\""), json);
        assertTrue(json.contains("\"version\":2"), json);
        assertTrue(json.contains("\"session_id\":\"sess-1\""), json);
        assertTrue(json.contains("\"payload\":{"), json);
    }

    @Test
    @DisplayName("wire 命名：响应体 snake_case（at_step，SE-7F 读 at_step）")
    void responseSerializesSnakeCase() {
        ObjectMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();

        String json = mapper.writeValueAsString(
                new SteerResponse(Boolean.TRUE, Boolean.TRUE, Boolean.FALSE, null, 4));

        assertTrue(json.contains("\"ok\":true"), json);
        assertTrue(json.contains("\"accepted\":true"), json);
        assertTrue(json.contains("\"pending\":false"), json);
        assertTrue(json.contains("\"at_step\":4"), json);
    }
}