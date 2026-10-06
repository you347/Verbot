package com.verbot.agent.client;

import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import tools.jackson.databind.ObjectMapper;

/**
 * {@link PythonInternalClient} 的 HTTP 实现（Spring {@link RestClient}）。
 *
 * <p>依据契约：{@code contracts/openapi/python-internal.yaml}（全局 {@code X-Internal-Key}）、
 * {@code doc/架构决策记录.md §5 边界铁律}（Java -> Python 走内部通道，localhost）。</p>
 *
 * <p>序列化：显式使用容器内的 {@code ObjectMapper}（已由 JacksonConfig 设为 snake_case）
 * 序列化请求体，保证下发字段名为 snake_case，不依赖底层转换器配置。</p>
 *
 * <p>安全说明：请求体含解密后的 {@code api_key}，本类<b>不打印请求体</b>，
 * 日志仅记录动作与路径。Python 侧当前（Wave1）返回 501 属预期，本类将其转成明确的业务错误。</p>
 */
@Component
public class HttpPythonInternalClient implements PythonInternalClient {

    private static final Logger log = LoggerFactory.getLogger(HttpPythonInternalClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpPythonInternalClient(ObjectMapper objectMapper,
                                    @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
                                    @Value("${verbot.internal-key:}") String internalKey) {
        this.restClient = RestClient.builder().baseUrl(pythonBaseUrl).build();
        this.objectMapper = objectMapper;
        this.internalKey = internalKey;
    }

    @Override
    public void startAgent(long agentId, AgentStartPayload payload) {
        post("/api/v1/agents/" + agentId + "/start", payload, "启动 Agent");
    }

    @Override
    public void stopAgent(long agentId) {
        post("/api/v1/agents/" + agentId + "/stop", null, "停止 Agent");
    }

    @Override
    public void executeTask(TaskExecutePayload payload) {
        post("/api/v1/tasks/execute", payload, "下发任务执行");
    }

    @Override
    public void stopTask(long taskId, TaskStopPayload payload) {
        post("/api/v1/tasks/" + taskId + "/stop", payload, "停止任务");
    }

    @Override
    public void submitTaskInput(long taskId, TaskInputPayload payload) {
        post("/api/v1/tasks/" + taskId + "/input", payload, "转发用户输入");
    }

    private void post(String path, Object payload, String action) {
        String body = serialize(payload);
        try {
            RestClient.RequestBodySpec spec = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON);
            if (body != null) {
                spec = spec.body(body);
            }
            spec.retrieve().toBodilessEntity();
            log.info("已下发 Python 内部接口：{} path={}", action, path);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 内部接口非成功响应：{} path={} status={}", action, path, status);
            if (status == 501) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR,
                        "Python 编排服务尚未就绪（HTTP 501，属 T6/Wave2 预期未完成）");
            }
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "调用 Python 内部接口失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
    }

    private String serialize(Object payload) {
        if (payload == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "序列化下发请求失败");
        }
    }
}