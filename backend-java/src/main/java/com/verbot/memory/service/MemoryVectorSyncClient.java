package com.verbot.memory.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Java -> Python 共享记忆向量同步客户端（CLC-R1 / R1-A，01 §4.3）。
 *
 * <p>端点：{@code POST /api/v1/memories/global/vector-sync}，携带 {@code X-Internal-Key}。
 * 所有失败显式抛出 {@link MemoryVectorSyncException}（只含稳定错误码，不含响应体/正文），
 * 由 worker 重试；绝不静默成功。</p>
 *
 * <p>日志只记录 memory_id / action / version / error_code，不记录正文。</p>
 */
@Component
public class MemoryVectorSyncClient {

    private static final Logger log = LoggerFactory.getLogger(MemoryVectorSyncClient.class);

    private static final String HEADER_INTERNAL_KEY = "X-Internal-Key";

    private static final String PATH = "/api/v1/memories/global/vector-sync";

    private final RestClient restClient;

    private final ObjectMapper objectMapper;

    private final String internalKey;

    public MemoryVectorSyncClient(
            ObjectMapper objectMapper,
            @Value("${verbot.python-base-url:http://localhost:8000}") String pythonBaseUrl,
            @Value("${verbot.internal-key:}") String internalKey,
            @Value("${verbot.internal-callback-key:}") String internalCallbackKey) {
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(5))
                .build();
        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(Duration.ofSeconds(10));
        this.restClient = RestClient.builder()
                .baseUrl(pythonBaseUrl)
                .requestFactory(requestFactory)
                .build();
        this.objectMapper = objectMapper;
        // 记忆向量同步属回调域（M-04 密钥分域）：未配置回调钥匙时回退主密钥。
        this.internalKey = internalCallbackKey == null || internalCallbackKey.isBlank()
                ? internalKey : internalCallbackKey;
    }

    /**
     * 同步一条共享记忆的当前状态。
     *
     * @param content upsert 时为当前正文（只发送，不写日志）；delete 时为 null
     */
    public MemoryVectorSyncResult sync(long userId,
                                       long memoryId,
                                       String action,
                                       int contentVersion,
                                       String content,
                                       String category) {
        String dedupeKey = dedupeKey(userId, memoryId, action, contentVersion);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("user_id", userId);
        payload.put("memory_id", memoryId);
        payload.put("action", action);
        payload.put("content_version", contentVersion);
        payload.put("dedupe_key", dedupeKey);
        if ("upsert".equals(action)) {
            payload.put("content", content);
            if (category != null) {
                payload.put("category", category);
            }
        }

        String responseBody;
        try {
            responseBody = restClient.post()
                    .uri(PATH)
                    .header(HEADER_INTERNAL_KEY, internalKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(objectMapper.writeValueAsString(payload))
                    .retrieve()
                    .body(String.class);
        } catch (RestClientResponseException ex) {
            throw new MemoryVectorSyncException("http_" + ex.getStatusCode().value());
        } catch (RuntimeException ex) {
            throw new MemoryVectorSyncException(classify(ex));
        }

        return parseResult(responseBody, userId, memoryId, action, contentVersion);
    }

    private MemoryVectorSyncResult parseResult(String responseBody,
                                               long userId,
                                               long memoryId,
                                               String action,
                                               int contentVersion) {
        JsonNode root;
        try {
            root = objectMapper.readTree(responseBody);
        } catch (RuntimeException ex) {
            throw new MemoryVectorSyncException("protocol");
        }
        if (root == null || !root.isObject() || root.path("code").asInt(-1) != 200) {
            throw new MemoryVectorSyncException("protocol");
        }
        JsonNode data = root.path("data");
        if (!data.isObject()) {
            throw new MemoryVectorSyncException("protocol");
        }
        boolean applied = data.path("applied").asBoolean(false);
        JsonNode reason = data.path("reason");
        boolean stale = !reason.isNull() && !reason.isMissingNode()
                && "stale".equals(reason.asText());
        if (!applied && !stale) {
            throw new MemoryVectorSyncException("not_applied");
        }
        int sourceVersion = data.path("source_version").asInt(0);
        JsonNode chroma = data.path("chroma_id");
        String chromaId = chroma.isNull() || chroma.isMissingNode() ? null : chroma.asText();
        log.debug("共享记忆向量同步返回：memory_id={} action={} version={} applied={} stale={}",
                memoryId, action, contentVersion, applied, stale);
        return new MemoryVectorSyncResult(applied, stale, sourceVersion, chromaId);
    }

    private static String classify(RuntimeException ex) {
        String name = ex.getClass().getSimpleName().toLowerCase();
        if (name.contains("timeout")) {
            return "timeout";
        }
        if (name.contains("connect") || name.contains("io")) {
            return "io";
        }
        return "client";
    }

    /** {@code sha256(user_id|memory_id|action|content_version)}，64 位小写十六进制。 */
    static String dedupeKey(long userId, long memoryId, String action, int contentVersion) {
        String raw = userId + "|" + memoryId + "|" + action + "|" + contentVersion;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(raw.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new MemoryVectorSyncException("sha256_unavailable");
        }
    }

}
