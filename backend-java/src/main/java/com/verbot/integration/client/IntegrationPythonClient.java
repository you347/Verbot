package com.verbot.integration.client;

import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.ServiceUnavailableException;
import com.verbot.common.api.ResultCode;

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
import java.util.Map;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Java → Python 侧栏内部能力客户端（Kwey/DayMind 状态与派发、只读终端）。
 *
 * <p>与 {@code HttpPythonInternalClient} 同口径：localhost + {@code X-Internal-Key}，
 * 统一响应体 {@code {code,message,data}} 只取 {@code data}。失败抛 503/50001，
 * 不回显 Python 原始响应（可能含外部服务细节）。</p>
 */
@Component
public class IntegrationPythonClient {

    private static final Logger log = LoggerFactory.getLogger(IntegrationPythonClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    private final String internalTaskKey;

    private final String internalCallbackKey;

    public IntegrationPythonClient(ObjectMapper objectMapper,
                                   @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
                                   @Value("${verbot.internal-key:}") String internalKey,
                                   @Value("${verbot.internal-task-key:}") String internalTaskKey,
                                   @Value("${verbot.internal-callback-key:}") String internalCallbackKey) {
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(5))
                .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(httpClient);
        factory.setReadTimeout(Duration.ofSeconds(20));
        this.restClient = RestClient.builder()
                .baseUrl(pythonBaseUrl)
                .requestFactory(factory)
                .build();
        this.objectMapper = objectMapper;
        this.internalKey = internalKey;
        this.internalTaskKey = internalTaskKey;
        this.internalCallbackKey = internalCallbackKey;
    }

    /**
     * 按路径选钥（M-04 密钥分域）：只读终端能执行命令，归任务/执行域；
     * 集成状态/派发属回调域。对应域钥匙未配置时回退主密钥。
     */
    private String keyFor(String path) {
        boolean taskScoped = path != null && path.startsWith("/api/v1/terminal/");
        String domainKey = taskScoped ? internalTaskKey : internalCallbackKey;
        return domainKey == null || domainKey.isBlank() ? internalKey : domainKey;
    }

    /** GET 集成状态。 */
    public JsonNode status() {
        return get("/api/v1/integrations/status", Map.of(), "读取集成状态");
    }

    /** POST 派发。 */
    public JsonNode dispatch(Map<String, Object> payload) {
        return post("/api/v1/integrations/dispatch", payload, "派发任务");
    }

    /** GET DayMind 任务快照。 */
    public JsonNode daymindTasks() {
        return get("/api/v1/integrations/daymind/tasks", Map.of(), "读取 DayMind 任务");
    }

    /** GET Kwey 笔记详情。 */
    public JsonNode kweyNote(String path) {
        return get("/api/v1/integrations/kwey/note", Map.of("path", path), "读取 Kwey 笔记");
    }

    /** POST 只读终端执行。 */
    public JsonNode terminalExec(Map<String, Object> payload) {
        return post("/api/v1/terminal/exec", payload, "执行终端命令");
    }

    private JsonNode get(String path, Map<String, Object> query, String action) {
        try {
            String body = restClient.get()
                    .uri(uriBuilder -> {
                        uriBuilder.path(path);
                        query.forEach((key, value) -> {
                            if (value != null && !String.valueOf(value).isBlank()) {
                                uriBuilder.queryParam(key, value);
                            }
                        });
                        return uriBuilder.build();
                    })
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .retrieve()
                    .body(String.class);
            return parseData(body, action);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 侧栏接口非成功响应：{} path={} status={}", action, path, status);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    action + "失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 侧栏接口：{} path={}", action, path);
            throw new ServiceUnavailableException("Python 服务不可用，请确认服务已启动");
        }
    }

    private JsonNode post(String path, Map<String, Object> payload, String action) {
        String body;
        try {
            body = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, action + "请求序列化失败");
        }
        try {
            String response = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(body)
                    .retrieve()
                    .body(String.class);
            return parseData(response, action);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 侧栏接口非成功响应：{} path={} status={}", action, path, status);
            if (status == 503) {
                throw new ServiceUnavailableException(action + "失败：沙箱或外部服务不可用");
            }
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    action + "失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 侧栏接口：{} path={}", action, path);
            throw new ServiceUnavailableException("Python 服务不可用，请确认服务已启动");
        }
    }

    private JsonNode parseData(String response, String action) {
        if (response == null || response.isBlank()) {
            throw new ServiceUnavailableException(action + "失败：Python 返回空响应");
        }
        try {
            JsonNode root = objectMapper.readTree(response);
            JsonNode data = root.path("data");
            if (data.isMissingNode() || data.isNull()) {
                throw new ServiceUnavailableException(action + "失败：Python 返回数据为空");
            }
            return data;
        } catch (ServiceUnavailableException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ServiceUnavailableException(action + "失败：解析 Python 响应异常");
        }
    }
}
