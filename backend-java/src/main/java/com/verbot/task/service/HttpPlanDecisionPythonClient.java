package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.request.PlanDecisionPayload;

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
 * {@link PlanDecisionPythonClient} 的 HTTP 实现（R-02）。
 *
 * <p>依据 {@code contracts/openapi/python-internal.yaml#pythonTaskPlanDecision}：
 * {@code POST /api/v1/tasks/{task_id}/plan-decision}，全局 {@code X-Internal-Key}。
 * 与既有内部客户端一致地把 JDK HttpClient 固定为 HTTP/1.1（避免 h2c 明文升级导致
 * uvicorn 请求体丢失）。</p>
 *
 * <p>安全：不打印请求体（含用户意见/计划描述），只记录动作与路径。</p>
 */
@Component
public class HttpPlanDecisionPythonClient implements PlanDecisionPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpPlanDecisionPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpPlanDecisionPythonClient(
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
    public void submitPlanDecision(long taskId, PlanDecisionPayload payload) {
        String path = "/api/v1/tasks/" + taskId + "/plan-decision";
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
            log.info("已下发计划决策到 Python：path={}", path);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 计划决策接口非成功响应：path={} status={}", path, status);
            if (status == 501) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR,
                        "Python 计划决策服务尚未就绪（HTTP 501）");
            }
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "调用 Python 计划决策接口失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 计划决策服务：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
    }

    private String serialize(PlanDecisionPayload payload) {
        if (payload == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "计划决策序列化失败");
        }
    }
}