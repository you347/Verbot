package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.ClarifyResumeData;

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
 * {@link ClarifyPythonClient} 的 HTTP 实现（Spring {@link RestClient}）。
 *
 * <p>依据契约：{@code contracts/openapi/python-internal.yaml}
 * （{@code POST /api/v1/tasks/{task_id}/clarify}，全局 {@code X-Internal-Key}；
 * 只经 localhost 内部通道，ADR §5 边界铁律）。</p>
 *
 * <p><b>错误码映射</b>（沿用既有族，不扩充码表）：</p>
 * <ul>
 *   <li>HTTP 409（{@code resume_token} 已失效 / 卡已 superseded|expired）→ 业务码 <b>40901</b>，HTTP 409；</li>
 *   <li>HTTP 404（任务/挂起上下文不存在）→ <b>40401</b>；</li>
 *   <li>HTTP 400（参数/会话非法）→ <b>40001</b>；</li>
 *   <li>其余（含连不上）→ <b>50001</b>，不静默、不伪造成功。</li>
 * </ul>
 *
 * <p>HTTP 版本固定 HTTP/1.1：与 {@code HttpPythonInternalClient} 同一处置 —— 默认 JDK 客户端会对明文
 * HTTP 发起 h2c 升级，uvicorn 不处理该升级导致请求体丢失。</p>
 */
@Component
public class HttpClarifyPythonClient implements ClarifyPythonClient {

    private static final Logger log = LoggerFactory.getLogger(HttpClarifyPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public HttpClarifyPythonClient(ObjectMapper objectMapper,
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
    public ClarifyResumeData submitClarify(long taskId, ClarifyPayload payload) {
        String path = "/api/v1/tasks/" + taskId + "/clarify";
        String body;
        try {
            body = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "序列化澄清续跑请求失败");
        }
        String responseBody;
        try {
            responseBody = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 澄清续跑非成功响应：path={} status={}", path, status);
            throw mapUpstreamError(status);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务（澄清续跑）：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
        log.info("已下发 Python 澄清续跑：task_id={} status=200", taskId);
        return parseData(responseBody);
    }

    @Override
    public void switchTaskMode(long taskId, String commandMode) {
        String path = "/api/v1/tasks/" + taskId + "/mode";
        String body;
        try {
            body = objectMapper.writeValueAsString(java.util.Map.of("command_mode", commandMode));
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "序列化模式切换请求失败");
        }
        String responseBody;
        try {
            responseBody = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 模式切换非成功响应：path={} status={}", path, status);
            throw mapUpstreamError(status);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务（模式切换）：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
        log.info("已下发 Python 模式切换：task_id={} command_mode={} status=200", taskId, commandMode);
        parseData(responseBody);
    }

    /**
     * 上游 HTTP 状态 → 冻结业务码（不扩充码表，409 复用 40901）。
     *
     * <p>包级可见 + 静态：便于单测直接断言映射，无需起真 HTTP 服务（不 mock 伪造真后端）。</p>
     */
    static BusinessException mapUpstreamError(int status) {
        if (status == 409) {
            return new BusinessException(ResultCode.ACCOUNT_EXISTS, "澄清卡已失效或已被处理（状态冲突）");
        }
        if (status == 404) {
            return new BusinessException(ResultCode.NOT_FOUND, "澄清挂起上下文不存在或已过期");
        }
        if (status == 400) {
            return new BusinessException(ResultCode.PARAM_INVALID, "澄清续跑请求不合法（resume_token / session_id）");
        }
        return new BusinessException(ResultCode.INTERNAL_ERROR,
                "调用 Python 澄清续跑接口失败（HTTP " + status + "）");
    }

    /** 解析 Python {@code {code, message, data}} 响应体中的 data。 */
    private ClarifyResumeData parseData(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 澄清续跑接口返回空响应");
        }
        try {
            ClarifyEnvelope envelope = objectMapper.readValue(responseBody, ClarifyEnvelope.class);
            if (envelope == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 澄清续跑接口返回数据为空");
            }
            return envelope.getData() != null ? envelope.getData() : new ClarifyResumeData();
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 澄清续跑响应失败");
        }
    }

    /** Python 内部接口统一响应体外壳 {@code {code, message, data}}（只读）。 */
    private static final class ClarifyEnvelope {

        private int code;

        private String message;

        private ClarifyResumeData data;

        public int getCode() {
            return code;
        }

        public void setCode(int code) {
            this.code = code;
        }

        public String getMessage() {
            return message;
        }

        public void setMessage(String message) {
            this.message = message;
        }

        public ClarifyResumeData getData() {
            return data;
        }

        public void setData(ClarifyResumeData data) {
            this.data = data;
        }
    }
}