package probe;

import com.verbot.tool.cache.ToolCacheMetricsRecorder;
import com.verbot.tool.cache.controller.InternalToolCacheMetricsController;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Import;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H4-01 × H2-02：缓存指标从「HTTP 上报」到「Prometheus 文本」的端到端验证。
 *
 * <p>只装配两个 Bean（recorder + controller），不引入业务 Bean / DB；开启 prometheus
 * 端点后 POST 一批增量，再从 {@code /actuator/prometheus} 读回同名序列，
 * 证明 Python 侧上报的 hit/miss/bypass 真的进了 registry。</p>
 */
@SpringBootTest(
        classes = ActuatorProbeApplication.class,
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "management.endpoints.web.exposure.include=health,prometheus",
                "management.health.defaults.enabled=false"
        })
@Import({ToolCacheMetricsRecorder.class, InternalToolCacheMetricsController.class})
class ToolCacheMetricsEndpointTest {

    private static final HttpClient CLIENT = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    @LocalServerPort
    private int port;

    private HttpResponse<String> postMetrics(String body) throws Exception {
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create("http://127.0.0.1:" + port + "/api/v1/internal/tool-cache/metrics"))
                .timeout(Duration.ofSeconds(10))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body))
                .build();
        return CLIENT.send(request, HttpResponse.BodyHandlers.ofString());
    }

    private String scrape() throws Exception {
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create("http://127.0.0.1:" + port + "/actuator/prometheus"))
                .timeout(Duration.ofSeconds(10))
                .GET()
                .build();
        return CLIENT.send(request, HttpResponse.BodyHandlers.ofString()).body();
    }

    @Test
    @DisplayName("上报 hit/miss/bypass 后能在 /actuator/prometheus 读到对应序列")
    void reportThenScrape() throws Exception {
        assertEquals(200, postMetrics("{\"hits\":7,\"misses\":2,\"bypasses\":3}").statusCode());

        String text = scrape();
        assertTrue(text.contains("verbot_tool_cache_lookups_total"),
                "应导出 verbot_tool_cache_lookups_total");
        assertTrue(text.contains("result=\"hit\""), "应有 hit 序列");
        assertTrue(text.contains("result=\"miss\""), "应有 miss 序列");
        assertTrue(text.contains("result=\"bypass\""), "应有 bypass 序列");
        String hitLine = lineFor(text, "result=\"hit\"");
        assertTrue(hitLine.endsWith(" 7.0"), "hit 计数应为 7，实际行：" + hitLine);
        assertTrue(lineFor(text, "result=\"miss\"").endsWith(" 2.0"),
                "miss 计数应为 2：" + lineFor(text, "result=\"miss\""));
        assertTrue(lineFor(text, "result=\"bypass\"").endsWith(" 3.0"),
                "bypass 计数应为 3：" + lineFor(text, "result=\"bypass\""));
    }

    /** 找到含指定标签的样本行（Prometheus 文本里一行一个样本）。 */
    private static String lineFor(String text, String needle) {
        for (String line : text.split("\n")) {
            if (line.startsWith("verbot_tool_cache_lookups_total") && line.contains(needle)) {
                return line;
            }
        }
        return "(not found)";
    }

    private static String firstLine(String text, String needle) {
        for (String line : text.split("\n")) {
            if (line.startsWith(needle)) {
                return line;
            }
        }
        return "(not found)";
    }
}
