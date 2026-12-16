package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.task.dto.TeamPlanProposeEnvelope;
import com.verbot.task.dto.TeamPlanPythonPayload;
import com.verbot.task.dto.TeamPlanV1;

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
 * {@link TeamPlanPythonClient} 的 HTTP 实现（Spring {@link RestClient}）。
 *
 * <p>为什么单独实现而不是扩展 {@code PythonInternalClient}：WB-14 白名单只覆盖
 * {@code backend-java} 的 task 包，既有 {@code agent/client} 属冻结文件；
 * 本类在 task 包内复用同样的 localhost + {@code X-Internal-Key} 通道与 30s readTimeout。
 * Python 侧超时 25s &lt; 本类 30s，因此超时会以 HTTP 502 + 统一响应体返回。</p>
 *
 * <p>序列化使用容器内 {@code ObjectMapper}（已由 JacksonConfig 设为 snake_case），
 * 请求体只含父任务输入/Agent 简目/剩余预算，<b>不含</b> API key；本类不打印请求体。</p>
 */
@Component
public class HttpTeamPlanPythonClient implements TeamPlanPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpTeamPlanPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpTeamPlanPythonClient(ObjectMapper objectMapper,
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
    public TeamPlanV1 propose(long parentTaskId, TeamPlanPythonPayload payload) {
        String body = serialize(payload);
        String responseBody;
        try {
            RestClient.RequestBodySpec spec = restClient.post()
                    .uri("/api/v1/internal/tasks/" + parentTaskId + "/team-plan")
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON);
            if (body != null) {
                spec = spec.body(body);
            }
            responseBody = spec.retrieve().body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            String errorBody = e.getResponseBodyAsString();
            log.warn("Python 团队方案接口非成功响应：task_id={} status={}", parentTaskId, status);
            throw mapFailure(status, errorBody);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 团队方案服务：task_id={}", parentTaskId);
            throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "团队方案服务不可用，请稍后重试");
        }
        return parseResult(responseBody);
    }

    /** 把 Python 端点的 HTTP 状态映射为对外错误（400/422/502；不泄露内部细节）。 */
    static TeamPlanUpstreamException mapFailure(int status, String errorBody) {
        if (status == 400) {
            if (errorBody != null && errorBody.contains("team_disabled")) {
                return new TeamPlanUpstreamException(400, ResultCode.PARAM_INVALID.getCode(),
                        "team_disabled：团队功能未开启（Python ag_team_enabled=false）");
            }
            return new TeamPlanUpstreamException(400, ResultCode.PARAM_INVALID.getCode(),
                    "团队方案参数不合法，请调整后重试");
        }
        if (status == 422) {
            return new TeamPlanUpstreamException(422, ResultCode.PARAM_INVALID.getCode(),
                    "团队方案生成失败：模型输出不合法，请重试或手工调整");
        }
        return new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                "团队方案服务不可用（模型调用失败或超时），请稍后重试");
    }

    /** 解析 Python {@code {code,message,data:{team_plan:{...}}}} 响应体中的团队方案。 */
    TeamPlanV1 parseResult(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "团队方案服务返回空响应，请重试");
        }
        try {
            TeamPlanProposeEnvelope envelope =
                    objectMapper.readValue(responseBody, TeamPlanProposeEnvelope.class);
            if (envelope == null || envelope.getData() == null
                    || envelope.getData().getTeamPlan() == null
                    || envelope.getData().getTeamPlan().getMembers() == null
                    || envelope.getData().getTeamPlan().getMembers().isEmpty()) {
                throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                        "团队方案服务返回数据为空，请重试");
            }
            return envelope.getData().getTeamPlan();
        } catch (TeamPlanUpstreamException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new TeamPlanUpstreamException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "解析团队方案响应失败，请重试");
        }
    }

    private String serialize(Object payload) {
        if (payload == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new TeamPlanUpstreamException(500, ResultCode.INTERNAL_ERROR.getCode(),
                    "序列化团队方案请求失败");
        }
    }
}