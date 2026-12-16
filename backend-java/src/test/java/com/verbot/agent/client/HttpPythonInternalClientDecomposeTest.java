package com.verbot.agent.client;

import com.verbot.agent.client.dto.DecomposeAgentPayload;
import com.verbot.agent.client.dto.DecomposeTaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.common.api.ResultCode;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * WB-7A · Python 内部拆解通道单测（不起真实 HTTP 服务）。
 *
 * <p>覆盖：请求体 snake_case 序列化（含 Agent 简目、不含密钥字段）、
 * 响应解析、空响应/坏 JSON → 502、Python 状态 → 400/422/502 映射。</p>
 */
class HttpPythonInternalClientDecomposeTest {

    private JsonMapper objectMapper;

    private HttpPythonInternalClient client;

    @BeforeEach
    void setUp() {
        objectMapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();
        client = new HttpPythonInternalClient(objectMapper, "http://localhost:1", "unit-key", "", "");
    }

    @Test
    @DisplayName("请求体：snake_case 字段 + Agent 简目，无密钥字段")
    void payload_serializesSnakeCaseWithoutSecrets() throws Exception {
        DecomposeTaskPayload payload = new DecomposeTaskPayload();
        payload.setParentTaskId(123L);
        payload.setUserId(1L);
        payload.setInputText("审查接口");
        payload.setWorkspacePath("/tmp/ws");
        payload.setMaxSubtasks(3);
        payload.setInstruction("优先只读");
        payload.setAgents(List.of(new DecomposeAgentPayload(7L, "reviewer", "只读审查",
                List.of("file_read"))));

        String json = objectMapper.writeValueAsString(payload);

        assertTrue(json.contains("\"parent_task_id\":123"));
        assertTrue(json.contains("\"user_id\":1"));
        assertTrue(json.contains("\"max_subtasks\":3"));
        assertTrue(json.contains("\"agent_id\":7"));
        assertTrue(json.contains("\"tools\":[\"file_read\"]"));
        assertFalse(json.contains("api_key"));
        assertFalse(json.contains("system_prompt"));
    }

    @Test
    @DisplayName("响应解析：{code,message,data:{subtasks}} → 候选方案")
    void parseDecomposeResult_readsEnvelope() {
        String body = "{\"code\":200,\"message\":\"成功\",\"data\":{\"subtasks\":["
                + "{\"agent_id\":7,\"description\":\"审查命名\",\"depends_on\":[],\"reason\":\"只读\"},"
                + "{\"agent_id\":8,\"description\":\"补文档\",\"depends_on\":[0],\"reason\":\"写作\"}]}}";

        DecomposeTaskResult result = client.parseDecomposeResult(body);

        assertNotNull(result);
        assertEquals(2, result.getSubtasks().size());
        assertEquals(7L, result.getSubtasks().get(0).getAgentId());
        assertEquals(List.of(0), result.getSubtasks().get(1).getDependsOn());
        assertEquals("写作", result.getSubtasks().get(1).getReason());
    }

    @Test
    @DisplayName("空响应 / 坏 JSON / data 为空 → 502（不伪造方案）")
    void parseDecomposeResult_rejectsMalformedBody() {
        for (String body : List.of("", "  ", "not-json", "{\"code\":200,\"data\":null}")) {
            PythonDecomposeException ex = assertThrows(PythonDecomposeException.class,
                    () -> client.parseDecomposeResult(body));
            assertEquals(502, ex.getHttpStatus());
            assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("状态映射：400→400、422→422、其余（403/500/502）→502")
    void mapDecomposeFailure_mapsStatuses() {
        PythonDecomposeException badRequest = HttpPythonInternalClient.mapDecomposeFailure(400);
        assertEquals(400, badRequest.getHttpStatus());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), badRequest.getCode());

        PythonDecomposeException invalid = HttpPythonInternalClient.mapDecomposeFailure(422);
        assertEquals(422, invalid.getHttpStatus());
        assertEquals(ResultCode.PARAM_INVALID.getCode(), invalid.getCode());
        assertTrue(invalid.getMessage().contains("模型输出不合法"));

        for (int status : List.of(403, 500, 502, 503)) {
            PythonDecomposeException upstream = HttpPythonInternalClient.mapDecomposeFailure(status);
            assertEquals(502, upstream.getHttpStatus());
            assertEquals(ResultCode.INTERNAL_ERROR.getCode(), upstream.getCode());
        }
    }

    @Test
    @DisplayName("错误文案不含 prompt/密钥字样（V-6）")
    void mapDecomposeFailure_messagesAreSafe() {
        for (int status : new int[] {400, 422, 403, 500, 502}) {
            String message = HttpPythonInternalClient.mapDecomposeFailure(status).getMessage();
            assertFalse(message.toLowerCase().contains("api key"));
            assertFalse(message.contains("sk-"));
            assertFalse(message.contains("prompt"));
        }
    }
}