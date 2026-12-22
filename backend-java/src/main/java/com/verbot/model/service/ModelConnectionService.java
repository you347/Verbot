package com.verbot.model.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.model.dto.response.ModelTestResult;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.UnknownHostException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.Locale;
import java.util.Map;

/**
 * 模型连接测试（首次使用引导 / 模型设置）。用最小的 OpenAI 兼容 chat/completions 请求
 * 验证 API 地址可达、API Key 有效、模型名称存在；不泄露任何密钥或内部拓扑。
 */
@Service
public class ModelConnectionService {

    private final ModelMapper modelMapper;
    private final ApiKeyMapper apiKeyMapper;
    private final AesUtils aesUtils;
    private final HttpClient httpClient;
    private final Duration requestTimeout;
    private final ObjectMapper objectMapper = new ObjectMapper();

    @Autowired
    public ModelConnectionService(ModelMapper modelMapper, ApiKeyMapper apiKeyMapper, AesUtils aesUtils) {
        this(modelMapper, apiKeyMapper, aesUtils,
                HttpClient.newBuilder()
                        .connectTimeout(Duration.ofSeconds(4))
                        .version(HttpClient.Version.HTTP_1_1)
                        .build(),
                Duration.ofSeconds(8));
    }

    /** 包级可见：单测注入本地 HttpServer 客户端与更短超时。 */
    ModelConnectionService(ModelMapper modelMapper, ApiKeyMapper apiKeyMapper, AesUtils aesUtils,
                           HttpClient httpClient, Duration requestTimeout) {
        this.modelMapper = modelMapper;
        this.apiKeyMapper = apiKeyMapper;
        this.aesUtils = aesUtils;
        this.httpClient = httpClient;
        this.requestTimeout = requestTimeout;
    }

    public ModelTestResult test(long modelId) {
        long userId = requireLoginUserId();
        Model model = modelMapper.selectOne(Wrappers.<Model>lambdaQuery()
                .eq(Model::getId, modelId)
                .eq(Model::getUserId, userId)
                .last("LIMIT 1"));
        if (model == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "模型不存在");
        }
        ApiKey apiKey = apiKeyMapper.selectOne(Wrappers.<ApiKey>lambdaQuery()
                .eq(ApiKey::getId, model.getApiKeyId())
                .eq(ApiKey::getUserId, userId)
                .last("LIMIT 1"));
        if (apiKey == null || !Boolean.TRUE.equals(apiKey.getIsActive())) {
            return failed("not_configured", "模型绑定的 API Key 不可用，请重新配置", 0);
        }
        String baseUrl = resolveBaseUrl(model, apiKey);
        if (!StringUtils.hasText(baseUrl)) {
            return failed("not_configured", "未配置模型 API 地址", 0);
        }
        URI endpoint;
        try {
            endpoint = URI.create(resolveEndpoint(baseUrl));
        } catch (IllegalArgumentException e) {
            return failed("not_configured", "模型 API 地址格式不正确", 0);
        }

        String plainKey;
        try {
            plainKey = aesUtils.decrypt(apiKey.getEncryptedKey());
        } catch (RuntimeException e) {
            return failed("not_configured", "API Key 无法解密，请重新保存密钥", 0);
        }
        if (!StringUtils.hasText(plainKey)) {
            return failed("not_configured", "API Key 为空，请重新配置", 0);
        }

        String body;
        try {
            body = objectMapper.writeValueAsString(Map.of(
                    "model", model.getModelName(),
                    "messages", new Object[] { Map.of("role", "user", "content", "ping") },
                    "max_tokens", 1,
                    "stream", false));
        } catch (Exception e) {
            return failed("http_error", "无法构造模型测试请求", 0);
        }

        long started = System.nanoTime();
        try {
            HttpRequest request = HttpRequest.newBuilder(endpoint)
                    .timeout(requestTimeout)
                    .header("Authorization", "Bearer " + plainKey)
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(body))
                    .build();
            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            long elapsed = elapsedMs(started);
            int status = response.statusCode();
            if (status >= 200 && status < 300) {
                ModelTestResult ok = new ModelTestResult();
                ok.setOk(true);
                ok.setReasonCode("ok");
                ok.setMessage("模型连接正常");
                ok.setLatencyMs(elapsed);
                return ok;
            }
            return mapHttpError(status, response.body(), elapsed);
        } catch (HttpTimeoutException e) {
            return failed("unreachable", "模型服务响应超时，请检查 API 地址或网络", elapsedMs(started));
        } catch (ConnectException | UnknownHostException e) {
            return failed("unreachable", "API 地址不可达，请检查网络或 API 地址", elapsedMs(started));
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return failed("unreachable", "模型连接测试被中断，请重试", elapsedMs(started));
        } catch (IOException | RuntimeException e) {
            return failed("unreachable", "API 地址不可达，请检查网络或 API 地址", elapsedMs(started));
        }
    }

    private static final String DASHSCOPE_DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1";
    private static final String DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com/v1";

    /**
     * 有效 Base URL：模型自定义 → API Key 自定义 → 提供商默认。
     *
     * <p>与 Python 侧口径对齐：模型和 API Key 都未填 base_url 时，dashscope/bailian/qwen
     * 回落 {@code DASHSCOPE_BASE_URL}（默认百炼 OpenAI 兼容端点）；deepseek 回落官方端点。
     * 其余未知提供商仍视为未配置，不猜测地址。</p>
     */
    static String resolveBaseUrl(Model model, ApiKey apiKey) {
        if (model != null && StringUtils.hasText(model.getBaseUrl())) {
            return model.getBaseUrl().trim();
        }
        if (apiKey != null && StringUtils.hasText(apiKey.getBaseUrl())) {
            return apiKey.getBaseUrl().trim();
        }
        String provider = model != null && StringUtils.hasText(model.getProvider())
                ? model.getProvider()
                : (apiKey != null ? apiKey.getProvider() : null);
        return defaultBaseUrlForProvider(provider);
    }

    static String defaultBaseUrlForProvider(String provider) {
        String normalized = provider == null ? "" : provider.trim().toLowerCase(Locale.ROOT);
        if ("dashscope".equals(normalized) || "bailian".equals(normalized) || "qwen".equals(normalized)) {
            String configured = System.getenv("DASHSCOPE_BASE_URL");
            return StringUtils.hasText(configured) ? configured.trim() : DASHSCOPE_DEFAULT_BASE_URL;
        }
        if ("deepseek".equals(normalized)) {
            String configured = System.getenv("DEEPSEEK_BASE_URL");
            return StringUtils.hasText(configured) ? configured.trim() : DEEPSEEK_DEFAULT_BASE_URL;
        }
        return "";
    }

    static String resolveEndpoint(String baseUrl) {
        String endpoint = baseUrl.trim().replaceAll("/+$", "");
        if (endpoint.endsWith("/chat/completions")) {
            return endpoint;
        }
        if (!endpoint.endsWith("/v1")) {
            endpoint = endpoint + "/v1";
        }
        return endpoint + "/chat/completions";
    }

    private ModelTestResult mapHttpError(int status, String responseBody, long elapsed) {
        String lower = responseBody == null ? "" : responseBody.toLowerCase(Locale.ROOT);
        if (status == 401 || status == 403) {
            return failed("invalid_key", "API Key 无效或没有访问权限", elapsed);
        }
        if (status == 404) {
            return failed("model_not_found", "模型名称不存在，或 API 地址不正确", elapsed);
        }
        if (status == 429) {
            return failed("rate_limited", "请求过于频繁或账户额度不足", elapsed);
        }
        if (status == 400 && (lower.contains("model") || lower.contains("does not exist"))) {
            return failed("model_not_found", "模型名称不存在，或 API 地址不正确", elapsed);
        }
        if (status >= 500) {
            return failed("upstream_error", "模型服务暂时不可用（HTTP " + status + "），请稍后重试", elapsed);
        }
        return failed("http_error", "模型连接失败（HTTP " + status + "），请检查配置", elapsed);
    }

    private ModelTestResult failed(String reasonCode, String message, long latencyMs) {
        ModelTestResult result = new ModelTestResult();
        result.setOk(false);
        result.setReasonCode(reasonCode);
        result.setMessage(message);
        result.setLatencyMs(latencyMs);
        return result;
    }

    private long elapsedMs(long startedNanos) {
        return Math.max(0, (System.nanoTime() - startedNanos) / 1_000_000);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
