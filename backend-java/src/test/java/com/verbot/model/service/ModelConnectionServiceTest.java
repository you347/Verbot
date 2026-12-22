package com.verbot.model.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.sun.net.httpserver.HttpServer;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.model.dto.response.ModelTestResult;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.junit.jupiter.MockitoExtension;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.when;

/**
 * {@link ModelConnectionService} 单元测试：本地 HttpServer 验证成功/无效 Key/模型不存在/限流/上游异常/不可达，
 * 以及不重复拼接 endpoint、未配置与越权模型。
 */
@ExtendWith(MockitoExtension.class)
class ModelConnectionServiceTest {

    private static final long USER_ID = 1L;
    private static final String KEY_MATERIAL = "0123456789abcdef".repeat(4);
    private static final AesUtils AES = new AesUtils(KEY_MATERIAL);

    @Mock
    private ModelMapper modelMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;

    private HttpServer server;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Model.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    @AfterEach
    void stopServer() {
        if (server != null) {
            server.stop(0);
            server = null;
        }
    }

    private static class Captured {
        final AtomicReference<String> auth = new AtomicReference<>();
        final AtomicReference<String> body = new AtomicReference<>();
        final AtomicReference<String> path = new AtomicReference<>();
    }

    private String startServer(int status, String responseBody, Captured captured) throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            captured.auth.set(exchange.getRequestHeaders().getFirst("Authorization"));
            captured.path.set(exchange.getRequestURI().getPath());
            captured.body.set(new String(exchange.getRequestBody().readAllBytes()));
            byte[] bytes = responseBody.getBytes(java.nio.charset.StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
            exchange.close();
        });
        server.start();
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    private Model model(String baseUrl) {
        Model model = new Model();
        model.setId(7L);
        model.setUserId(USER_ID);
        model.setApiKeyId(3L);
        model.setProvider("bailian");
        model.setModelName("qwen3.8-flash");
        model.setDisplayName("Qwen Flash");
        model.setBaseUrl(baseUrl);
        model.setIsActive(true);
        return model;
    }

    private ApiKey apiKey(String baseUrl, boolean active) {
        ApiKey key = new ApiKey();
        key.setId(3L);
        key.setUserId(USER_ID);
        key.setEncryptedKey(AES.encrypt("sk-test-key"));
        key.setBaseUrl(baseUrl);
        key.setIsActive(active);
        return key;
    }

    private ModelConnectionService service(String modelBaseUrl, String keyBaseUrl, boolean keyActive) {
        when(modelMapper.selectOne(any())).thenReturn(model(modelBaseUrl));
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey(keyBaseUrl, keyActive));
        HttpClient client = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(1))
                .version(HttpClient.Version.HTTP_1_1)
                .build();
        return new ModelConnectionService(modelMapper, apiKeyMapper, AES, client, Duration.ofSeconds(2));
    }

    private ModelTestResult run(ModelConnectionService service) {
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            return service.test(7L);
        }
    }

    @Test
    @DisplayName("200：返回 ok，携带 Bearer Key 与正确的 chat/completions 请求")
    void test_success() throws Exception {
        Captured captured = new Captured();
        String base = startServer(200, "{\"choices\":[{\"message\":{\"content\":\"pong\"}}]}", captured);
        ModelTestResult result = run(service(base + "/v1", null, true));

        assertTrue(result.getOk());
        assertEquals("ok", result.getReasonCode());
        assertEquals("Bearer sk-test-key", captured.auth.get());
        assertEquals("/v1/chat/completions", captured.path.get());
        assertTrue(captured.body.get().contains("\"model\":\"qwen3.8-flash\""));
        assertTrue(result.getLatencyMs() >= 0);
    }

    @Test
    @DisplayName("Base URL 已是完整 /chat/completions 时不重复拼接")
    void test_fullEndpointNotDuplicated() throws Exception {
        Captured captured = new Captured();
        String base = startServer(200, "{}", captured);
        ModelTestResult result = run(service(base + "/v1/chat/completions", null, true));
        assertTrue(result.getOk());
        assertEquals("/v1/chat/completions", captured.path.get());
    }

    @Test
    @DisplayName("Base URL 继承 API Key 的 base_url")
    void test_inheritsKeyBaseUrl() throws Exception {
        Captured captured = new Captured();
        String base = startServer(200, "{}", captured);
        ModelTestResult result = run(service(null, base + "/compatible-mode/v1", true));
        assertTrue(result.getOk());
        assertEquals("/compatible-mode/v1/chat/completions", captured.path.get());
    }

    @Test
    @DisplayName("401/403 → invalid_key；404 → model_not_found；429 → rate_limited；5xx → upstream_error")
    void test_httpErrorMapping() throws Exception {
        Captured captured = new Captured();
        String base401 = startServer(401, "{\"error\":\"invalid api key\"}", captured);
        ModelTestResult r401 = run(service(base401 + "/v1", null, true));
        assertFalse(r401.getOk());
        assertEquals("invalid_key", r401.getReasonCode());
        server.stop(0);

        String base404 = startServer(404, "{\"error\":\"model not found\"}", captured);
        ModelTestResult r404 = run(service(base404 + "/v1", null, true));
        assertEquals("model_not_found", r404.getReasonCode());
        server.stop(0);

        String base429 = startServer(429, "{}", captured);
        ModelTestResult r429 = run(service(base429 + "/v1", null, true));
        assertEquals("rate_limited", r429.getReasonCode());
        server.stop(0);

        String base500 = startServer(503, "{}", captured);
        ModelTestResult r500 = run(service(base500 + "/v1", null, true));
        assertEquals("upstream_error", r500.getReasonCode());
        assertTrue(r500.getMessage().contains("503"));
        server.stop(0);
        server = null;
    }

    @Test
    @DisplayName("400 且响应提到 model → model_not_found")
    void test_badRequestModelNotFound() throws Exception {
        Captured captured = new Captured();
        String base = startServer(400, "{\"error\":\"model does not exist\"}", captured);
        ModelTestResult result = run(service(base + "/v1", null, true));
        assertEquals("model_not_found", result.getReasonCode());
    }

    @Test
    @DisplayName("不可达：返回 unreachable（不抛异常）")
    void test_unreachable() {
        ModelTestResult result = run(service("http://127.0.0.1:1/v1", null, true));
        assertFalse(result.getOk());
        assertEquals("unreachable", result.getReasonCode());
        assertTrue(result.getMessage().contains("不可达") || result.getMessage().contains("超时"));
    }

    @Test
    @DisplayName("未配置 base_url（且无提供商默认）/ Key 停用 / Key 无法解密 → not_configured")
    void test_notConfigured() {
        Model custom = model(null);
        custom.setProvider("custom");
        when(modelMapper.selectOne(any())).thenReturn(custom);
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey(null, true));
        HttpClient client = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(1))
                .version(HttpClient.Version.HTTP_1_1)
                .build();
        ModelTestResult noUrl = run(
                new ModelConnectionService(modelMapper, apiKeyMapper, AES, client, Duration.ofSeconds(2)));
        assertFalse(noUrl.getOk());
        assertEquals("not_configured", noUrl.getReasonCode());
        assertEquals(0L, noUrl.getLatencyMs());

        ModelTestResult inactive = run(service("https://example.com/v1", null, false));
        assertEquals("not_configured", inactive.getReasonCode());

        when(modelMapper.selectOne(any())).thenReturn(model("https://example.com/v1"));
        ApiKey broken = apiKey(null, true);
        broken.setEncryptedKey("not-a-valid-cipher");
        when(apiKeyMapper.selectOne(any())).thenReturn(broken);
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            ModelTestResult r = new ModelConnectionService(modelMapper, apiKeyMapper, AES).test(7L);
            assertEquals("not_configured", r.getReasonCode());
            assertTrue(r.getMessage().contains("无法解密"));
        }
    }

    @Test
    @DisplayName("他人模型不可测试：抛 NOT_FOUND")
    void test_notOwnedModel() {
        when(modelMapper.selectOne(any())).thenReturn(null);
        try (MockedStatic<StpUtil> stp = mockStatic(StpUtil.class)) {
            stp.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
            ModelConnectionService svc = new ModelConnectionService(modelMapper, apiKeyMapper, AES);
            BusinessException ex = assertThrows(BusinessException.class, () -> svc.test(99L));
            assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        }
    }

    @Test
    @DisplayName("resolveEndpoint 归一：去尾斜杠 / 补 /v1 与 /chat/completions")
    void test_resolveEndpoint() {
        List<String> cases = new ArrayList<>(List.of(
                "https://api.example.com",
                "https://api.example.com/v1/",
                "https://api.example.com/compatible-mode/v1",
                "https://api.example.com/v1/chat/completions"
        ));
        assertEquals("https://api.example.com/v1/chat/completions", ModelConnectionService.resolveEndpoint(cases.get(0)));
        assertEquals("https://api.example.com/v1/chat/completions", ModelConnectionService.resolveEndpoint(cases.get(1)));
        assertEquals("https://api.example.com/compatible-mode/v1/chat/completions", ModelConnectionService.resolveEndpoint(cases.get(2)));
        assertEquals("https://api.example.com/v1/chat/completions", ModelConnectionService.resolveEndpoint(cases.get(3)));
    }

    @Test
    @DisplayName("Base URL 缺失时回落提供商默认端点（仅已知 OpenAI 兼容提供商）")
    void test_providerDefaultBaseUrl() {
        String dashscope = ModelConnectionService.defaultBaseUrlForProvider("dashscope");
        assertTrue(dashscope.contains("dashscope.aliyuncs.com"));
        assertTrue(dashscope.endsWith("/compatible-mode/v1"));
        assertEquals(dashscope, ModelConnectionService.defaultBaseUrlForProvider("bailian"));
        assertEquals(dashscope, ModelConnectionService.defaultBaseUrlForProvider("qwen"));
        assertTrue(ModelConnectionService.defaultBaseUrlForProvider("deepseek").contains("api.deepseek.com"));
        assertEquals("", ModelConnectionService.defaultBaseUrlForProvider("custom"));
        assertEquals("", ModelConnectionService.defaultBaseUrlForProvider(null));
    }

    @Test
    @DisplayName("Base URL 优先级：模型自定义 > API Key 自定义 > 提供商默认")
    void test_resolveBaseUrlPrecedence() {
        Model model = model("https://model.example.com/v1");
        ApiKey key = apiKey("https://key.example.com/v1", true);
        assertEquals("https://model.example.com/v1", ModelConnectionService.resolveBaseUrl(model, key));

        model.setBaseUrl(null);
        assertEquals("https://key.example.com/v1", ModelConnectionService.resolveBaseUrl(model, key));

        key.setBaseUrl(null);
        String fallback = ModelConnectionService.resolveBaseUrl(model, key);
        assertTrue(fallback.contains("dashscope.aliyuncs.com"));

        model.setProvider("custom");
        assertEquals("", ModelConnectionService.resolveBaseUrl(model, key));
    }
}
