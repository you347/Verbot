package com.verbot.agent.client;

import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * M-04 密钥分域：Java 出站按请求路径选择任务钥匙 / 回调钥匙。
 *
 * <p>用本地 {@link HttpServer} 捕获 {@code X-Internal-Key} 实际取值，不依赖真实 Python 服务；
 * 规则必须与 {@code ai-python/app/routers/internal.py} 的 router 分组保持一致。</p>
 */
class HttpPythonInternalClientKeyDomainTest {

    private HttpServer server;

    private final List<String> paths = new CopyOnWriteArrayList<>();

    private final List<String> keys = new CopyOnWriteArrayList<>();

    @BeforeEach
    void setUp() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            paths.add(exchange.getRequestURI().getPath());
            keys.add(exchange.getRequestHeaders().getFirst("X-Internal-Key"));
            byte[] body = "{\"code\":200,\"message\":\"ok\",\"data\":{}}"
                    .getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            try (OutputStream out = exchange.getResponseBody()) {
                out.write(body);
            }
        });
        server.start();
    }

    @AfterEach
    void tearDown() {
        server.stop(0);
    }

    private HttpPythonInternalClient client(String mainKey, String taskKey, String callbackKey) {
        String base = "http://127.0.0.1:" + server.getAddress().getPort();
        return new HttpPythonInternalClient(
                JsonMapper.builder().build(), base, mainKey, taskKey, callbackKey);
    }

    @Test
    @DisplayName("任务路径用任务钥匙，回调路径用回调钥匙")
    void selectsKeyByPath() {
        HttpPythonInternalClient client = client("main-key", "task-key", "callback-key");

        client.executeTask(null);
        client.startAgent(5L, null);
        client.compactSession(1L, 2L, "sess-1", 3);

        assertEquals("/api/v1/tasks/execute", paths.get(0));
        assertEquals("task-key", keys.get(0));
        assertEquals("/api/v1/agents/5/start", paths.get(1));
        assertEquals("task-key", keys.get(1));
        assertEquals("/api/v1/sessions/sess-1/compact", paths.get(2));
        assertEquals("callback-key", keys.get(2));
    }

    @Test
    @DisplayName("未配置域钥匙时回退主密钥")
    void fallsBackToMainKey() {
        HttpPythonInternalClient client = client("main-key", "", "");

        client.executeTask(null);
        client.compactSession(1L, 2L, "sess-2", 3);

        assertEquals("main-key", keys.get(0));
        assertEquals("main-key", keys.get(1));
    }
}
