package com.verbot.task.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import java.net.http.HttpClient;
import java.time.Duration;

import tools.jackson.databind.ObjectMapper;

/**
 * {@link ToolPermissionPythonClient} 的 HTTP 实现（Spring {@link RestClient}）。
 *
 * <p>依据契约：{@code contracts/openapi/python-internal.yaml}
 * （{@code POST /api/v1/tasks/{task_id}/permission}，全局 {@code X-Internal-Key}；
 * 只经 localhost 内部通道，ADR §5 边界铁律）。</p>
 *
 * <p>错误映射（V2-A1）：</p>
 * <ul>
 *   <li>HTTP 404（无挂起/已超时）→ {@code upstreamStatus=404}，service 标 expired → HTTP 410；</li>
 *   <li>HTTP 409（绑定不符/决定冲突）→ {@code upstreamStatus=409}，service 标 failed → HTTP 409；</li>
 *   <li>其余非 2xx / 连不上 → service 标 failed → HTTP 500，允许同决定重试。</li>
 * </ul>
 *
 * <p>HTTP 版本固定 HTTP/1.1：与既有 Python 内部客户端同一处置（uvicorn 不处理 h2c 升级）。</p>
 */
@Component
public class HttpToolPermissionPythonClient implements ToolPermissionPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpToolPermissionPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpToolPermissionPythonClient(
            ObjectMapper objectMapper,
            @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
            @Value("${verbot.internal-key:}") String internalKey,
            @Value("${verbot.internal-task-key:}") String internalTaskKey) {
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(10))
                .build();
        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(Duration.ofSeconds(30));
        this.restClient = RestClient.builder()
                .baseUrl(pythonBaseUrl)
                .requestFactory(requestFactory)
                .build();
        this.objectMapper = objectMapper;
        this.internalKey = internalTaskKey == null || internalTaskKey.isBlank()
                ? internalKey : internalTaskKey;
    }

    @Override
    public void submitDecision(long approvalTaskId, ToolPermissionDecisionPayload payload) {
        String path = "/api/v1/tasks/" + approvalTaskId + "/permission";
        String body;
        try {
            body = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new ToolPermissionForwardException(null, "序列化审批回执失败");
        }
        try {
            restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .toBodilessEntity();
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 审批回执非成功响应：path={} status={}", path, status);
            throw new ToolPermissionForwardException(status, "Python 审批回执失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务（审批回执）：path={}", path);
            throw new ToolPermissionForwardException(null, "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
        log.info("已转发 Python 审批回执：approval_task_id={} request_id={}",
                approvalTaskId, payload.requestId());
    }
}