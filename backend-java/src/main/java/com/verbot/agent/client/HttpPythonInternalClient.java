package com.verbot.agent.client;

import com.verbot.agent.client.dto.AgentDraftPayload;
import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.client.dto.CommMessagePayload;
import com.verbot.agent.client.dto.DecomposeTaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.agent.client.dto.MemoryReindexPayload;
import com.verbot.agent.client.dto.MemoryReindexResult;
import com.verbot.agent.client.dto.MemorySearchData;
import com.verbot.agent.client.dto.MemorySearchPayload;
import com.verbot.agent.client.dto.MandateRevokedPayload;
import com.verbot.agent.client.dto.McpTestData;
import com.verbot.agent.client.dto.McpTestPayload;
import com.verbot.agent.client.dto.PythonTaskSnapshotData;
import com.verbot.agent.client.dto.PythonTaskSnapshotsData;
import com.verbot.agent.client.dto.SessionCompactData;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.client.dto.TaskPermissionPayload;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.agent.dto.response.AgentDraftData;
import com.verbot.learning.dto.LearningDecayData;
import com.verbot.learning.dto.LearningRuntimeStateData;
import com.verbot.learning.dto.TaskFeedbackData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.ServiceUnavailableException;

import java.util.LinkedHashMap;
import java.util.Map;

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

import tools.jackson.databind.JsonNode;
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
 *
 * <p><b>HTTP 版本（M1-H 阻塞 B 修复）：</b>默认 {@code RestClient.builder()} 在无 Apache/Jetty
 * 客户端时会选用 JDK {@link HttpClient}，对明文 HTTP 会发起 h2c 升级
 * （{@code Connection: Upgrade, HTTP2-Settings} / {@code Upgrade: h2c}），而 uvicorn 不处理该升级
 * 导致请求体丢失、FastAPI 返回 400。此处显式将 JDK {@link HttpClient} 固定为 HTTP/1.1，
 * 关闭 h2c 明文升级，保证内部接口按 HTTP/1.1 投递完整请求体。</p>
 */
@Component
public class HttpPythonInternalClient implements PythonInternalClient {

    private static final Logger log = LoggerFactory.getLogger(HttpPythonInternalClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    /** 任务/执行域路径前缀：与 Python 侧 ``task_router`` 的挂载范围保持一致。 */
    private static final String TASK_PATH_PREFIX = "/api/v1/tasks/";

    /** 团队计划/作业与恢复重挂（Python 内部分域仍在任务通道）。 */
    private static final String INTERNAL_TASK_PATH_PREFIX = "/api/v1/internal/tasks/";

    /** 通信中心转发可驱动 Agent 运行，归任务通道。 */
    private static final String COMM_PATH_PREFIX = "/api/v1/comm/";

    /** 死信 effect 重放会重新执行副作用，归任务通道。 */
    private static final String EFFECT_PATH_PREFIX = "/api/v1/effects/";

    /** Agent 启停（``/api/v1/agents/{id}/start|stop``）；草稿 ``/agents/draft`` 属回调域。 */
    private static final java.util.regex.Pattern AGENT_LIFECYCLE_PATH =
            java.util.regex.Pattern.compile("^/api/v1/agents/\\d+/(start|stop)$");

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    /** 主密钥：仅在对应域钥匙未配置时兜底（兼容旧部署）。 */
    private final String internalKey;

    private final String internalTaskKey;

    private final String internalCallbackKey;

    public HttpPythonInternalClient(ObjectMapper objectMapper,
                                    @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
                                    @Value("${verbot.internal-key:}") String internalKey,
                                    @Value("${verbot.internal-task-key:}") String internalTaskKey,
                                    @Value("${verbot.internal-callback-key:}") String internalCallbackKey) {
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
        this.internalKey = internalKey;
        this.internalTaskKey = internalTaskKey;
        this.internalCallbackKey = internalCallbackKey;
    }

    /**
     * 按请求路径选择内部密钥（M-04 密钥分域）。
     *
     * <p>任务/执行域用任务钥匙，其余用回调钥匙；对应钥匙未配置时回退主密钥，
     * 保证旧部署（只有 {@code VERBOT_INTERNAL_KEY}）行为不变。规则必须与
     * {@code ai-python/app/routers/internal.py} 的 router 分组一致，否则会 403。</p>
     */
    String keyFor(String path) {
        String domainKey = isTaskScoped(path) ? internalTaskKey : internalCallbackKey;
        return domainKey == null || domainKey.isBlank() ? internalKey : domainKey;
    }

    private static boolean isTaskScoped(String path) {
        if (path == null || path.isEmpty()) {
            return false;
        }
        return path.startsWith(TASK_PATH_PREFIX)
                || path.startsWith(INTERNAL_TASK_PATH_PREFIX)
                || path.startsWith(COMM_PATH_PREFIX)
                || path.startsWith(EFFECT_PATH_PREFIX)
                || AGENT_LIFECYCLE_PATH.matcher(path).matches();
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
    public AgentDraftData draftAgent(AgentDraftPayload payload) {
        return postForDraft("/api/v1/agents/draft", payload);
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
    public void pauseTask(long taskId) {
        post("/api/v1/tasks/" + taskId + "/pause", Map.of(), "暂停任务");
    }

    @Override
    public void resumeTask(long taskId) {
        post("/api/v1/tasks/" + taskId + "/resume", Map.of(), "恢复任务");
    }

    @Override
    public void notifyMandateRevoked(long taskId, String reason) {
        post("/api/v1/tasks/" + taskId + "/mandate/revoked",
                new MandateRevokedPayload(reason), "通知 Mandate 撤销");
    }

    @Override
    public void submitTaskInput(long taskId, TaskInputPayload payload) {
        post("/api/v1/tasks/" + taskId + "/input", payload, "转发用户输入");
    }

    @Override
    public TaskFeedbackData submitTaskFeedback(long taskId, long userId, long agentId, boolean useful) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("user_id", userId);
        payload.put("agent_id", agentId);
        payload.put("useful", useful);
        String responseBody = postForBody(
                "/api/v1/tasks/" + taskId + "/feedback", payload, "任务显式评价");
        return parseTaskFeedbackData(responseBody);
    }

    private TaskFeedbackData parseTaskFeedbackData(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 显式评价接口返回空响应");
        }
        try {
            JsonNode root = objectMapper.readTree(responseBody);
            JsonNode data = root == null ? null : root.get("data");
            if (data == null || data.isNull()) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 显式评价接口返回数据为空");
            }
            TaskFeedbackData out = new TaskFeedbackData();
            JsonNode taskIdNode = data.get("task_id");
            out.setTaskId(taskIdNode == null || taskIdNode.isNull() ? null : taskIdNode.asLong());
            JsonNode signalNode = data.get("signal");
            out.setSignal(signalNode == null || signalNode.isNull() || signalNode.asText().isBlank()
                    ? null : signalNode.asText());
            out.setApplied(intOrZero(data, "applied"));
            out.setPrivateCount(intOrZero(data, "private_count"));
            out.setSharedCount(intOrZero(data, "shared_count"));
            out.setDuplicate(boolOrFalse(data, "duplicate"));
            out.setDisabled(boolOrFalse(data, "disabled"));
            out.setNoRecall(boolOrFalse(data, "no_recall"));
            return out;
        } catch (BusinessException e) {
            throw e;
        } catch (Exception e) {
            log.warn("显式评价响应解析失败：{}", e.getClass().getSimpleName());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 显式评价响应失败");
        }
    }

    private static boolean boolOrFalse(JsonNode node, String field) {
        JsonNode value = node.get(field);
        return value != null && !value.isNull() && value.asBoolean(false);
    }

    @Override
    public LearningRuntimeStateData getLearningRuntimeState() {
        String path = "/api/v1/internal/learning/runtime-state";
        String responseBody;
        try {
            responseBody = restClient.get()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 学习运行时状态非成功响应：path={} status={}", path, status);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "调用 Python 内部接口失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 学习运行时状态返回空响应");
        }
        try {
            JsonNode root = objectMapper.readTree(responseBody);
            JsonNode data = root == null ? null : root.get("data");
            if (data == null || data.isNull()) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 学习运行时状态返回数据为空");
            }
            LearningRuntimeStateData out = new LearningRuntimeStateData();
            out.setLearningFeedbackEnabled(boolOrFalse(data, "learning_feedback_enabled"));
            out.setUtilityRerankMode(textOrNull(data, "utility_rerank_mode"));
            out.setHybridMode(textOrNull(data, "hybrid_mode"));
            return out;
        } catch (BusinessException e) {
            throw e;
        } catch (Exception e) {
            log.warn("学习运行时状态响应解析失败：{}", e.getClass().getSimpleName());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 学习运行时状态失败");
        }
    }

    @Override
    public LearningDecayData triggerLearningDecay(double minDays, int maxRows) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("min_days", minDays);
        payload.put("max_rows", maxRows);
        String responseBody = postForBody(
                "/api/v1/internal/learning/decay", payload, "私有记忆效用衰减");
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 效用衰减接口返回空响应");
        }
        try {
            JsonNode root = objectMapper.readTree(responseBody);
            JsonNode data = root == null ? null : root.get("data");
            if (data == null || data.isNull()) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 效用衰减接口返回数据为空");
            }
            LearningDecayData out = new LearningDecayData();
            out.setScanned(longOrZero(data, "scanned"));
            out.setUpdated(longOrZero(data, "updated"));
            out.setSkipped(longOrZero(data, "skipped"));
            return out;
        } catch (BusinessException e) {
            throw e;
        } catch (Exception e) {
            log.warn("效用衰减响应解析失败：{}", e.getClass().getSimpleName());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 效用衰减响应失败");
        }
    }

    private static long longOrZero(JsonNode node, String field) {
        JsonNode value = node.get(field);
        return value == null || value.isNull() ? 0L : value.asLong(0L);
    }

    @Override
    public void submitToolPermission(long taskId, TaskPermissionPayload payload) {
        post("/api/v1/tasks/" + taskId + "/permission", payload, "转发操作许可");
    }

    @Override
    public void runSupervisor(SupervisorTaskPayload payload) {
        post("/api/v1/tasks/supervisor", payload, "下发多 Agent 编排");
    }

    @Override
    public void sendCommMessage(CommMessagePayload payload) {
        post("/api/v1/comm/messages", payload, "下发通信中心转发");
    }

    /**
     * 自动拆解（WB-7A）：一次请求一次 LLM 调用，Python 零副作用。
     *
     * <p>Python 侧超时（25s）小于本类 readTimeout（30s），故超时/失败会以
     * HTTP 502 + 统一响应体返回，由 {@link #mapDecomposeFailure(int)} 映射成
     * 面向用户的安全文案；<b>不读取/回显</b> Python 响应体中的细节。</p>
     */
    @Override
    public DecomposeTaskResult decomposeTask(DecomposeTaskPayload payload) {
        String responseBody = postForDecompose("/api/v1/tasks/decompose", payload);
        return parseDecomposeResult(responseBody);
    }

    @Override
    public SessionCompactData compactSession(long userId, long agentId, String sessionId, int keepRecent) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("user_id", userId);
        payload.put("agent_id", agentId);
        payload.put("keep_recent", keepRecent);
        String path = "/api/v1/sessions/" + sessionId + "/compact";
        String body;
        try {
            body = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(serialize(payload))
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("会话压缩非成功响应：path={} status={}", path, status);
            // 400 多为「上下文还很短」等可直接展示的原因，透传 Python 的安全文案（截断）。
            String message = extractErrorMessage(e.getResponseBodyAsString());
            throw new BusinessException(
                    status >= 500 ? ResultCode.INTERNAL_ERROR : ResultCode.PARAM_INVALID,
                    message != null ? message : "会话压缩失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务：path={}", path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
        return parseSessionCompact(body);
    }

    private SessionCompactData parseSessionCompact(String body) {
        try {
            JsonNode root = objectMapper.readTree(body == null || body.isBlank() ? "{}" : body);
            JsonNode data = root.get("data");
            if (data == null || data.isNull()) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "会话压缩响应缺少 data");
            }
            SessionCompactData out = new SessionCompactData();
            out.setSessionId(textOrNull(data, "session_id"));
            out.setStrategy(textOrNull(data, "strategy"));
            out.setBeforeTokens(intOrZero(data, "before_tokens"));
            out.setAfterTokens(intOrZero(data, "after_tokens"));
            out.setSourceMessages(intOrZero(data, "source_messages"));
            out.setKeptMessages(intOrZero(data, "kept_messages"));
            out.setModel(textOrNull(data, "model"));
            out.setSummary(textOrNull(data, "summary"));
            return out;
        } catch (BusinessException e) {
            throw e;
        } catch (Exception e) {
            log.warn("会话压缩响应解析失败：{}", e.getClass().getSimpleName());
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "会话压缩响应解析失败");
        }
    }

    private String extractErrorMessage(String body) {
        if (body == null || body.isBlank()) {
            return null;
        }
        try {
            JsonNode root = objectMapper.readTree(body);
            JsonNode message = root.get("message");
            if (message == null || message.isNull()) {
                return null;
            }
            String text = message.asText();
            if (text == null || text.isBlank()) {
                return null;
            }
            return text.length() > 120 ? text.substring(0, 120) : text;
        } catch (Exception ignored) {
            return null;
        }
    }

    private static String textOrNull(JsonNode node, String field) {
        JsonNode value = node.get(field);
        if (value == null || value.isNull()) {
            return null;
        }
        String text = value.asText();
        return text == null || text.isBlank() ? null : text;
    }

    private static int intOrZero(JsonNode node, String field) {
        JsonNode value = node.get(field);
        return value == null || value.isNull() ? 0 : value.asInt(0);
    }

    @Override
    public MemorySearchData searchMemories(MemorySearchPayload payload) {
        String responseBody = postForBody("/api/v1/memories/search", payload, "记忆语义检索");
        return parseMemorySearchData(responseBody);
    }

    @Override
    public MemoryReindexResult reindexMemories(MemoryReindexPayload payload) {
        String responseBody = postForBody("/api/v1/memories/reindex", payload, "记忆索引重建");
        return parseMemoryReindexResult(responseBody);
    }

    @Override
    public McpTestData testMcpServer(McpTestPayload payload) {
        String responseBody = postForBody("/api/v1/mcp/test", payload, "测试 MCP 连接");
        return parseMcpTestData(responseBody);
    }

    /** 解析 Python {@code {code, message, data:{ok,tools,error}}} 响应体。 */
    private McpTestData parseMcpTestData(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python MCP 测试接口返回空响应");
        }
        try {
            McpTestEnvelope envelope = objectMapper.readValue(responseBody, McpTestEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python MCP 测试接口返回数据为空");
            }
            return envelope.getData();
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python MCP 测试响应失败");
        }
    }

    /**
     * 列出任务 AG-4 checkpoint（Wave 2，只读）。
     *
     * <p>只读 GET，携带 {@code X-Internal-Key}；Python 4xx 按资源/参数错误抛出，
     * 5xx 或连接失败抛 {@link ServiceUnavailableException}（对外 503）。</p>
     */
    @Override
    public PythonTaskSnapshotsData listTaskSnapshots(long taskId, String workspacePath, int limit) {
        Map<String, Object> query = new LinkedHashMap<>();
        query.put("workspace_path", workspacePath);
        query.put("limit", limit);
        String responseBody = getForBody("/api/v1/tasks/" + taskId + "/snapshots", query,
                "列出任务快照");
        return parseTaskSnapshots(responseBody);
    }

    @Override
    public PythonTaskSnapshotData getTaskSnapshot(long taskId, String checkpointId,
                                                  String workspacePath, String path,
                                                  Integer contextLines, Integer maxChars) {
        Map<String, Object> query = new LinkedHashMap<>();
        query.put("workspace_path", workspacePath);
        query.put("path", path);
        query.put("context_lines", contextLines);
        query.put("max_chars", maxChars);
        String responseBody = getForBody(
                "/api/v1/tasks/" + taskId + "/snapshots/" + checkpointId, query, "读取任务快照");
        return parseTaskSnapshot(responseBody);
    }

    /**
     * 只读 GET（统一内部通道）：携带 {@code X-Internal-Key}，失败按 404/400/503 映射。
     *
     * <p>仅用于快照证据：4xx 不降级为「空数据」，由上层决定 steps 降级；5xx/连接失败
     * 一律 503，避免把上游故障伪装成「没有变更」。</p>
     */
    private String getForBody(String path, Map<String, Object> query, String action) {
        try {
            return restClient.get()
                    .uri(uriBuilder -> {
                        uriBuilder.path(path);
                        query.forEach((key, value) -> {
                            if (value != null && !(value instanceof String s && s.isBlank())) {
                                uriBuilder.queryParam(key, value);
                            }
                        });
                        return uriBuilder.build();
                    })
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 快照接口非成功响应：{} path={} status={}", action, path, status);
            throw mapSnapshotFailure(status, action);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 快照服务：{} path={}", action, path);
            throw new ServiceUnavailableException("Python 快照服务不可用，请稍后重试");
        }
    }

    /**
     * 快照接口 HTTP 状态映射（Wave 2）：
     * 404 → 40401（checkpoint/任务目录不存在）；400/409 → 40001（路径越界/工作区不一致）；
     * 其余（5xx 等）→ 503（{@link ServiceUnavailableException}，业务码 50001）。
     */
    static RuntimeException mapSnapshotFailure(int status, String action) {
        if (status == 404) {
            return new BusinessException(ResultCode.NOT_FOUND, action + "不存在或不属于该任务");
        }
        if (status == 400 || status == 409) {
            return new BusinessException(ResultCode.PARAM_INVALID,
                    action + "请求不合法（路径越界或工作区不一致）");
        }
        return new ServiceUnavailableException("Python 快照服务不可用（HTTP " + status + "）");
    }

    /** 解析快照列表响应体 {@code {code,message,data}}；空/坏响应按 503 处理。 */
    PythonTaskSnapshotsData parseTaskSnapshots(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new ServiceUnavailableException("Python 快照服务返回空响应");
        }
        try {
            SnapshotListEnvelope envelope =
                    objectMapper.readValue(responseBody, SnapshotListEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new ServiceUnavailableException("Python 快照服务返回数据为空");
            }
            return envelope.getData();
        } catch (ServiceUnavailableException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ServiceUnavailableException("解析 Python 快照响应失败");
        }
    }

    /** 解析快照详情响应体 {@code {code,message,data}}；空/坏响应按 503 处理。 */
    PythonTaskSnapshotData parseTaskSnapshot(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new ServiceUnavailableException("Python 快照服务返回空响应");
        }
        try {
            SnapshotDetailEnvelope envelope =
                    objectMapper.readValue(responseBody, SnapshotDetailEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new ServiceUnavailableException("Python 快照服务返回数据为空");
            }
            return envelope.getData();
        } catch (ServiceUnavailableException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ServiceUnavailableException("解析 Python 快照响应失败");
        }
    }

    private void post(String path, Object payload, String action) {
        String body = serialize(payload);
        try {
            RestClient.RequestBodySpec spec = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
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

    /**
     * 读取返回体的 POST（M1-B draft）：Python 内部接口统一返回
     * {@code {code, message, data}}，本方法解析 {@code data} 并返回。
     *
     * <p>与 {@link #post} 一致地携带 {@code X-Internal-Key}；失败抛明确的业务错误
     * （不静默、不伪造）。是否转兜底由上层服务决定。</p>
     */
    private AgentDraftData postForDraft(String path, AgentDraftPayload payload) {
        String responseBody = postForBody(path, payload, "生成 Agent 定义草稿");
        return parseDraftData(responseBody);
    }

    /**
     * 读取返回体的 POST（统一内部通道）：携带 {@code X-Internal-Key}，失败抛明确业务错误。
     *
     * <p>与 {@link #post} 的区别：本方法返回原始响应体，供上层解析 {@code data}。</p>
     */
    private String postForBody(String path, Object payload, String action) {
        String body = serialize(payload);
        try {
            RestClient.RequestBodySpec spec = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .contentType(MediaType.APPLICATION_JSON);
            if (body != null) {
                spec = spec.body(body);
            }
            return spec.retrieve().body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 内部接口非成功响应：{} path={} status={}", action, path, status);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "调用 Python 内部接口失败（HTTP " + status + "）");
        } catch (RestClientException e) {
            log.warn("无法连接 Python 内部服务：{} path={}", action, path);
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "无法连接 Python 内部服务，请确认 Python 服务已启动");
        }
    }

    /**
     * 读取返回体的自动拆解 POST（WB-7A）：失败按 400/422/502 抛安全文案，
     * 不把 Python 响应体（可能含模型细节）透传给用户。
     */
    private String postForDecompose(String path, Object payload) {
        String body = serialize(payload);
        try {
            RestClient.RequestBodySpec spec = restClient.post()
                    .uri(path)
                    .header(HEADER_INTERNAL_KEY, keyFor(path))
                    .contentType(MediaType.APPLICATION_JSON);
            if (body != null) {
                spec = spec.body(body);
            }
            return spec.retrieve().body(String.class);
        } catch (RestClientResponseException e) {
            int status = e.getStatusCode().value();
            log.warn("Python 自动拆解接口非成功响应：path={} status={}", path, status);
            throw mapDecomposeFailure(status);
        } catch (RestClientException e) {
            log.warn("无法连接 Python 自动拆解服务：path={}", path);
            throw new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "自动拆解服务不可用，请稍后重试或手工填写子任务");
        }
    }

    /**
     * 把 Python 内部拆解端点的 HTTP 状态映射为对外错误（卡 §3.1：400/422/502）。
     *
     * <p>包级可见以便单测直接断言映射，不依赖真实 Python 服务。</p>
     */
    static PythonDecomposeException mapDecomposeFailure(int status) {
        if (status == 400) {
            return new PythonDecomposeException(400, ResultCode.PARAM_INVALID.getCode(),
                    "自动拆解参数不合法，请调整后重试");
        }
        if (status == 422) {
            return new PythonDecomposeException(422, ResultCode.PARAM_INVALID.getCode(),
                    "自动拆解失败：模型输出不合法，请重试或手工填写子任务");
        }
        // 其余（403 密钥不一致 / 500 / 502 / 其它）一律按上游不可用处理，不泄露内部状态
        return new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                "自动拆解服务不可用（模型调用失败或超时），请稍后重试或手工填写子任务");
    }

    /**
     * 解析 Python {@code {code,message,data}} 响应体中的 data（自动拆解方案）。
     *
     * <p>包级可见以便单测直接覆盖解析/空响应分支，不依赖真实 Python 服务。</p>
     */
    DecomposeTaskResult parseDecomposeResult(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "自动拆解服务返回空响应，请重试或手工填写子任务");
        }
        try {
            DecomposeEnvelope envelope = objectMapper.readValue(responseBody, DecomposeEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                        "自动拆解服务返回数据为空，请重试或手工填写子任务");
            }
            return envelope.getData();
        } catch (PythonDecomposeException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new PythonDecomposeException(502, ResultCode.INTERNAL_ERROR.getCode(),
                    "解析自动拆解响应失败，请重试或手工填写子任务");
        }
    }

    /** 解析 Python {@code {code, message, data}} 响应体中的 data（draft + fallback）。 */
    private AgentDraftData parseDraftData(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 草稿接口返回空响应");
        }
        try {
            InternalEnvelope envelope = objectMapper.readValue(responseBody, InternalEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 草稿接口返回数据为空");
            }
            return envelope.getData();
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 草稿响应失败");
        }
    }

    /** 解析 Python {@code {code, message, data}} 响应体中的 data（语义检索 items）。 */
    private MemorySearchData parseMemorySearchData(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 语义检索接口返回空响应");
        }
        try {
            MemorySearchEnvelope envelope = objectMapper.readValue(responseBody, MemorySearchEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 语义检索接口返回数据为空");
            }
            return envelope.getData();
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 语义检索响应失败");
        }
    }

    /** 解析 Python {@code {code, message, data}} 响应体中的 data（索引重建计数）。 */
    private MemoryReindexResult parseMemoryReindexResult(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 索引重建接口返回空响应");
        }
        try {
            MemoryReindexEnvelope envelope = objectMapper.readValue(responseBody, MemoryReindexEnvelope.class);
            if (envelope == null || envelope.getData() == null) {
                throw new BusinessException(ResultCode.INTERNAL_ERROR, "Python 索引重建接口返回数据为空");
            }
            return envelope.getData();
        } catch (BusinessException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "解析 Python 索引重建响应失败");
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

    /**
     * Python 内部接口统一响应体外壳 {@code {code, message, data}}。
     *
     * <p>仅用于读取，故仅声明字段与只读 getter；字段名与 Python
     * {@code app.schemas.common.InternalResponse} 一致。</p>
     */
    private static final class InternalEnvelope {

        private int code;

        private String message;

        private AgentDraftData data;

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

        public AgentDraftData getData() {
            return data;
        }

        public void setData(AgentDraftData data) {
            this.data = data;
        }
    }

    /** 索引重建响应体外壳（{@code {code, message, data:{indexed,skipped,...}}}）。 */
    private static final class MemoryReindexEnvelope {

        private int code;

        private String message;

        private MemoryReindexResult data;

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

        public MemoryReindexResult getData() {
            return data;
        }

        public void setData(MemoryReindexResult data) {
            this.data = data;
        }
    }

    /** 自动拆解响应体外壳（{@code {code, message, data:{subtasks:[...]}}}）。 */
    private static final class DecomposeEnvelope {

        private int code;

        private String message;

        private DecomposeTaskResult data;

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

        public DecomposeTaskResult getData() {
            return data;
        }

        public void setData(DecomposeTaskResult data) {
            this.data = data;
        }
    }

    /** 语义检索响应体外壳（{@code {code, message, data:{items}}}）。 */
    private static final class MemorySearchEnvelope {
        private int code;

        private String message;

        private MemorySearchData data;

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

        public MemorySearchData getData() {
            return data;
        }

        public void setData(MemorySearchData data) {
            this.data = data;
        }
    }

    /** MCP 连接测试响应体外壳（{@code {code, message, data:{ok,tools,error}}}）。 */
    private static final class McpTestEnvelope {

        private int code;

        private String message;

        private McpTestData data;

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

        public McpTestData getData() {
            return data;
        }

        public void setData(McpTestData data) {
            this.data = data;
        }
    }

    /** 快照列表响应体外壳（{@code {code, message, data:{available, checkpoints...}}}）。 */
    private static final class SnapshotListEnvelope {

        private int code;

        private String message;

        private PythonTaskSnapshotsData data;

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

        public PythonTaskSnapshotsData getData() {
            return data;
        }

        public void setData(PythonTaskSnapshotsData data) {
            this.data = data;
        }
    }

    /** 快照详情响应体外壳（{@code {code, message, data:{files, diff...}}}）。 */
    private static final class SnapshotDetailEnvelope {

        private int code;

        private String message;

        private PythonTaskSnapshotData data;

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

        public PythonTaskSnapshotData getData() {
            return data;
        }

        public void setData(PythonTaskSnapshotData data) {
            this.data = data;
        }
    }
}