package com.verbot.common.config;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;

import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H2-02：{@code application.yml} 的 actuator 暴露策略必须「默认只 health」。
 *
 * <p>为什么还要单测配置文件：端点行为已由 {@code probe/ActuatorDefaultExposureTest}
 * 用真实 HTTP 验证；这里额外守住「有人把 prometheus 写进默认 include」这种回归——
 * 它可能被 profile 覆盖或临时改动带进来，HTTP 测试只覆盖生效 profile。</p>
 */
class ManagementExposureConfigTest {

    private static final Path APPLICATION_YML =
            Paths.get("src", "main", "resources", "application.yml");

    @SuppressWarnings("unchecked")
    private static Map<String, Object> management() throws Exception {
        assertTrue(Files.exists(APPLICATION_YML), "配置文件不存在：" + APPLICATION_YML.toAbsolutePath());
        try (InputStream in = Files.newInputStream(APPLICATION_YML)) {
            Map<String, Object> root = new Yaml().load(in);
            assertNotNull(root);
            Map<String, Object> management = (Map<String, Object>) root.get("management");
            assertNotNull(management, "application.yml 缺少 management 段（H2-02）");
            return management;
        }
    }

    @SuppressWarnings("unchecked")
    private static List<String> exposedEndpoints() throws Exception {
        Map<String, Object> endpoints = (Map<String, Object>) management().get("endpoints");
        Map<String, Object> web = (Map<String, Object>) endpoints.get("web");
        Map<String, Object> exposure = (Map<String, Object>) web.get("exposure");
        Object include = exposure.get("include");
        if (include instanceof String text) {
            return List.of(text.split(","));
        }
        return (List<String>) include;
    }

    @Test
    @DisplayName("默认 exposure 只含 health，不含 prometheus（用户已拍板）")
    void prometheusNotExposedByDefault() throws Exception {
        List<String> exposed = exposedEndpoints();
        assertTrue(exposed.contains("health"), "health 应默认暴露：" + exposed);
        assertFalse(exposed.contains("prometheus"),
                "prometheus 不得进入默认 exposure.include：" + exposed);
        assertFalse(exposed.contains("*"), "禁止通配符暴露全部端点：" + exposed);
    }

    @Test
    @DisplayName("health 不展开组件明细（show-details=never）")
    void healthDetailsDisabled() throws Exception {
        @SuppressWarnings("unchecked")
        Map<String, Object> endpoint = (Map<String, Object>) management().get("endpoint");
        @SuppressWarnings("unchecked")
        Map<String, Object> health = (Map<String, Object>) endpoint.get("health");
        assertNotNull(health, "缺少 management.endpoint.health 配置");
        assertFalse("always".equals(health.get("show-details")),
                "show-details 不得为 always（会外泄组件细节）");
        assertTrue("never".equals(health.get("show-details")),
                "show-details 应为 never：" + health.get("show-details"));
    }

    @Test
    @DisplayName("公共标签只有 application（禁止 job_id/user_id 之类高基数标签）")
    void metricsTagsAreLowCardinality() throws Exception {
        @SuppressWarnings("unchecked")
        Map<String, Object> metricsConfig = (Map<String, Object>) management().get("metrics");
        assertNotNull(metricsConfig, "缺少 management.metrics 配置");
        @SuppressWarnings("unchecked")
        Map<String, Object> tags = (Map<String, Object>) metricsConfig.get("tags");
        assertNotNull(tags);
        assertFalse(tags.containsKey("job_id"));
        assertFalse(tags.containsKey("user_id"));
        assertFalse(tags.containsKey("task_id"));
    }
}
