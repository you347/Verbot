package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.task.dto.TeamRunPayload;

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
 * {@link TeamRunPythonClient} 的 HTTP 实现（Spring {@link RestClient}）。
 *
 * <p>与 {@code HttpTeamPlanPythonClient} 同一理由：WB-15 白名单只覆盖 task 包，
 * 冻结的 {@code agent/client} 不扩展；在 task 包内复用 localhost + {@code X-Internal-Key}
 * 通道与 30s readTimeout（Python 端点立即返回），请求体不含密钥、日志不打印请求体。</p>
 */
@Component
public class HttpTeamRunPythonClient implements TeamRunPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpTeamRunPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpTeamRunPythonClient(ObjectMapper objectMapper,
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
    public void startTeamRun(long parentTaskId, TeamRunPayload payload) {
        String body = serialize(payload);
        try {
            restClient.post()
                    .uri("/api/v1/internal/tasks/" + parentTaskId + "/team-run")
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            String errorBody = e.getResponseBodyAsString();
            log.warn("Python 团队执行接口非成功响应：task_id={} status={}", parentTaskId, status);
            throw mapFailure(status, errorBody);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 团队执行服务：task_id={}", parentTaskId);
            throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "团队执行服务不可用，请稍后重试");
        }
    }

    /** 错误映射（400/422/502，安全文案；不泄露内部细节）。 */
    static TeamPlanUpstreamException mapFailure(int status, String errorBody) {
        if (status == 400) {
            if (errorBody != null && errorBody.contains("team_disabled")) {
                return new TeamPlanUpstreamException(400, ResultCode.PARAM_INVALID.getCode(),
                        "team_disabled：团队功能未开启（Python ag_team_enabled=false）");
            }
            if (errorBody != null && errorBody.contains("team_isolation_unsupported")) {
                return new TeamPlanUpstreamException(400, ResultCode.PARAM_INVALID.getCode(),
                        "team_isolation_unsupported：团队执行暂不支持 worktree 隔离成员");
            }
            return new TeamPlanUpstreamException(400, ResultCode.PARAM_INVALID.getCode(),
                    "团队执行参数不合法，请调整后重试");
        }
        if (status == 422) {
            return new TeamPlanUpstreamException(422, ResultCode.PARAM_INVALID.getCode(),
                    "团队执行参数不合法，请调整后重试");
        }
        return new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                "团队执行服务不可用，请稍后重试");
    }

    private String serialize(Object payload) {
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new TeamPlanUpstreamException(500, ResultCode.INTERNAL_ERROR.getCode(),
                    "序列化团队执行请求失败");
        }
    }
}