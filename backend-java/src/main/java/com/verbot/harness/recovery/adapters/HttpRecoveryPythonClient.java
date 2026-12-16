package com.verbot.harness.recovery.adapters;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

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
import java.util.LinkedHashMap;
import java.util.Map;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * {@link RecoveryPythonClient} 的 HTTP 实现（H3-02）。
 *
 * <p>只走 localhost 内部通道并携带 {@code X-Internal-Key}；HTTP/1.1 固定与
 * {@code HttpPythonInternalClient} 同因（避免 JDK HttpClient h2c 升级导致请求体丢失）。</p>
 *
 * <p><b>安全</b>：日志只记录动作/路径/状态码，绝不打印请求体、checkpoint 正文或密钥。
 * checkpoint 404 返回 {@code null}（资格判定 fail-closed），其它非 2xx/连接失败显式抛错。</p>
 */
@Component
public class HttpRecoveryPythonClient implements RecoveryPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpRecoveryPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private static final String CHECKPOINT_PATH =
            "/api/v1/internal/tasks/{taskId}/recovery/checkpoint";

    private static final String REHANG_PATH =
            "/api/v1/internal/tasks/{taskId}/recovery/rehang";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpRecoveryPythonClient(
            ObjectMapper objectMapper,
            @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
            @Value("${verbot.internal-key:}") String internalKey,
            @Value("${verbot.internal-task-key:}") String internalTaskKey) {
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(5))
                .build();
        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(Duration.ofSeconds(15));
        this.restClient = RestClient.builder()
                .baseUrl(pythonBaseUrl)
                .requestFactory(requestFactory)
                .build();
        this.objectMapper = objectMapper;
        // 恢复检查点/重挂属任务通道（M-04 密钥分域）：未配置任务钥匙时回退主密钥。
        this.internalKey = internalTaskKey == null || internalTaskKey.isBlank()
                ? internalKey : internalTaskKey;
    }

    @Override
    public RecoveryCheckpointView fetchCheckpoint(long taskId, String sourceRunId) {
        String body;
        try {
            body = restClient.get()
                    .uri(uriBuilder -> uriBuilder.path(CHECKPOINT_PATH)
                            .queryParam("source_run_id", sourceRunId)
                            .build(taskId))
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            if (status == 404) {
                log.info("恢复 checkpoint 不存在（fail-closed）：task_id={}", taskId);
                return null;
            }
            log.warn("恢复 checkpoint 查询非成功响应：task_id={} status={}", taskId, status);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "读取恢复 checkpoint 失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 恢复 checkpoint 接口：task_id={}", taskId);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 恢复服务，请确认 Python 服务已启动");
        }
        return parseCheckpoint(taskId, sourceRunId, body);
    }

    @Override
    public void rehang(long taskId, String sourceRunId, String targetRunId,
                       String recoveryId, String policy) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("source_run_id", sourceRunId);
        payload.put("target_run_id", targetRunId);
        payload.put("recovery_id", recoveryId);
        payload.put("policy", policy);
        String body;
        try {
            body = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "序列化重挂请求失败");
        }
        try {
            restClient.post()
                    .uri(uriBuilder -> uriBuilder.path(REHANG_PATH).build(taskId))
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .toBodilessEntity();
            log.info("已请求 Python 重新挂起：task_id={} recovery_id={}", taskId, recoveryId);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 重新挂起非成功响应：task_id={} status={}", taskId, status);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "Python 重新挂起失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 重新挂起接口：task_id={}", taskId);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 恢复服务，请确认 Python 服务已启动");
        }
    }

    /**
     * 解析统一响应体的 {@code data}；缺字段/类型不符时返回 {@code null}（fail-closed）。
     *
     * <p>包级可见便于单测覆盖解析与失败分支，不依赖真实 Python 服务。</p>
     */
    RecoveryCheckpointView parseCheckpoint(long taskId, String sourceRunId, String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            return null;
        }
        JsonNode root;
        try {
            root = objectMapper.readTree(responseBody);
        } catch (RuntimeException e) {
            log.warn("恢复 checkpoint 响应不是合法 JSON：task_id={}", taskId);
            return null;
        }
        JsonNode data = root.path("data");
        if (data.isMissingNode() || data.isNull() || !data.isObject()) {
            return null;
        }
        JsonNode interrupts = data.path("interrupts");
        JsonNode state = data.path("state");
        JsonNode boundary = data.path("boundary");
        if (!state.isString() || !boundary.isString()) {
            return null;
        }
        return new RecoveryCheckpointView(
                taskId,
                sourceRunId,
                state.asString(),
                interrupts.isNumber() ? interrupts.asInt() : 0,
                boundary.asString(),
                readBoolean(data, "unknownTool", "unknown_tool"),
                readBoolean(data, "unfinishedNonIdempotentWrite",
                        "unfinished_non_idempotent_write"));
    }

    private static boolean readBoolean(JsonNode data, String camel, String snake) {
        JsonNode node = data.path(camel);
        if (node.isMissingNode() || node.isNull()) {
            node = data.path(snake);
        }
        return node.isBoolean() && node.asBoolean();
    }
}