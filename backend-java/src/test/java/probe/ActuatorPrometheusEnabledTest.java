package probe;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H2-02：显式把 prometheus 加进 exposure 后，端点必须真的可用（配置行为一致）。
 *
 * <p>这一条是「默认关闭」的对照组：证明 404 来自**暴露列表**，不是端点根本没注册。
 * 生产开启时仍需按 application.yml 注释里的 1/2/3 做访问控制。</p>
 */
@SpringBootTest(
        classes = ActuatorProbeApplication.class,
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "management.endpoints.web.exposure.include=health,prometheus")
class ActuatorPrometheusEnabledTest {

    private static final HttpClient CLIENT = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    @LocalServerPort
    private int port;

    private HttpResponse<String> get(String path) throws Exception {
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(10))
                .GET()
                .build();
        return CLIENT.send(request, HttpResponse.BodyHandlers.ofString());
    }

    @Test
    @DisplayName("显式开启后：prometheus 200 且返回 Prometheus 文本格式")
    void prometheusExposed_whenIncluded() throws Exception {
        HttpResponse<String> response = get("/actuator/prometheus");
        assertEquals(200, response.statusCode(), "显式开启后应 200：" + response.body());
        String body = response.body();
        assertTrue(body.contains("# HELP"), "应是 Prometheus 文本格式：" + body.substring(0, Math.min(200, body.length())));
        // JVM 基础指标（micrometer binder 默认注册）应出现在同一 registry 里
        assertTrue(body.contains("jvm_"), "应包含 JVM 指标：" + body.substring(0, Math.min(200, body.length())));
        assertTrue(response.headers().firstValue("Content-Type").orElse("").contains("text/plain"),
                "Content-Type 应为 text/plain（Prometheus 文本格式）");
    }
}
