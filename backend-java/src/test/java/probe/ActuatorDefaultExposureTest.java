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
 * H2-02 端点暴露行为（真实 HTTP，随机端口，不连 DB/Redis）。
 *
 * <p>验证的是 {@code application.yml} 里的**真实**配置（探针应用会加载 classpath 下的
 * application.yml / application-dev.yml），而不是在测试里另写一份：</p>
 * <ul>
 *   <li>{@code /actuator/health} → 200（默认暴露）；</li>
 *   <li>{@code /actuator/prometheus} → 404（默认**不**暴露；不是 401/403，避免暴露端点存在性）。</li>
 * </ul>
 */
@SpringBootTest(
        classes = ActuatorProbeApplication.class,
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        // 探针不连宿主依赖（Redis/MySQL/SMTP）：关掉全部健康 indicator，
        // 否则整体 status=DOWN（503）。这里验证的是「端点是否暴露」，不是「依赖是否健康」。
        properties = "management.health.defaults.enabled=false")
class ActuatorDefaultExposureTest {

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
    @DisplayName("默认配置：health 可达，prometheus 不可达（404）")
    void defaultExposure_healthOnly() throws Exception {
        HttpResponse<String> health = get("/actuator/health");
        assertEquals(200, health.statusCode(), "health 应默认可达：" + health.body());
        assertTrue(health.body().contains("\"status\""), "health 响应应含 status：" + health.body());

        HttpResponse<String> prometheus = get("/actuator/prometheus");
        assertEquals(404, prometheus.statusCode(),
                "prometheus 默认必须是 404（未暴露），实际：" + prometheus.statusCode());
    }

    @Test
    @DisplayName("默认配置：health 不展开组件明细（show-details=never）")
    void healthDetails_notExposed() throws Exception {
        String body = get("/actuator/health").body();
        assertTrue(!body.contains("\"components\""), "health 不应展开 components：" + body);
    }
}
