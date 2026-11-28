package com.verbot.task.controller;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;

import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * R-12J 契约对拍：{@code contracts/openapi/java-api.yaml} 的内部授权只读端点。
 *
 * <p>用 SnakeYAML 解析，冻结路径/方法/鉴权/响应字段（active、revoked、policy_version、
 * scope{workspace_path,allowed_tools}、revoked_at），防止 Java 与契约漂移。</p>
 */
class MandateInternalContractTest {

    private static final Path CONTRACT = Paths.get("..", "contracts", "openapi", "java-api.yaml");

    private static final String PATH = "/api/v1/internal/tasks/{task_id}/mandates/{mandate_id}";

    @SuppressWarnings("unchecked")
    private static Map<String, Object> loadContract() throws Exception {
        assertTrue(Files.exists(CONTRACT), "契约文件不存在：" + CONTRACT.toAbsolutePath());
        try (InputStream in = Files.newInputStream(CONTRACT)) {
            Map<String, Object> root = new Yaml().load(in);
            assertNotNull(root);
            return root;
        }
    }

    @Test
    @DisplayName("端点冻结：GET + internalKey + 200/401/404")
    @SuppressWarnings("unchecked")
    void endpointFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, Object> paths = (Map<String, Object>) root.get("paths");
        assertNotNull(paths);
        Map<String, Object> item = (Map<String, Object>) paths.get(PATH);
        assertNotNull(item, "契约缺少内部授权只读端点：" + PATH);

        Map<String, Object> operation = (Map<String, Object>) item.get("get");
        assertNotNull(operation, "端点必须为 GET");
        assertEquals("internalTaskMandateStatus", operation.get("operationId"));
        assertTrue(((List<?>) operation.get("tags")).contains("internal"));

        List<Map<String, Object>> security = (List<Map<String, Object>>) operation.get("security");
        assertNotNull(security);
        assertTrue(security.stream().anyMatch(entry -> entry.containsKey("internalKey")),
                "内部端点必须使用 internalKey（X-Internal-Key）");

        List<Map<String, Object>> parameters = (List<Map<String, Object>>) operation.get("parameters");
        Map<String, Map<String, Object>> byName = new LinkedHashMap<>();
        for (Map<String, Object> parameter : parameters) {
            byName.put(String.valueOf(parameter.get("name")), parameter);
        }
        assertNotNull(byName.get("task_id"));
        assertNotNull(byName.get("mandate_id"));
        assertEquals("path", byName.get("task_id").get("in"));
        assertEquals("path", byName.get("mandate_id").get("in"));
        assertEquals(Boolean.TRUE, byName.get("task_id").get("required"));
        assertEquals(Boolean.TRUE, byName.get("mandate_id").get("required"));

        Map<String, Object> responses = (Map<String, Object>) operation.get("responses");
        assertNotNull(responses.get("200"));
        assertNotNull(responses.get("401"));
        assertNotNull(responses.get("404"));
    }

    @Test
    @DisplayName("响应字段冻结：active/revoked/policy_version/scope{workspace_path,allowed_tools}/revoked_at")
    @SuppressWarnings("unchecked")
    void schemaFieldsFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, Object> schemas = (Map<String, Object>)
                ((Map<String, Object>) root.get("components")).get("schemas");
        Map<String, Object> schema = (Map<String, Object>) schemas.get("InternalMandateStatusData");
        assertNotNull(schema, "契约缺少 InternalMandateStatusData");

        Map<String, Object> properties = (Map<String, Object>) schema.get("properties");
        assertEquals(List.of("active", "revoked", "policy_version", "scope", "revoked_at"),
                properties.keySet().stream().map(String::valueOf).toList(),
                "响应字段必须冻结且顺序稳定");

        List<String> required = ((List<?>) schema.get("required")).stream()
                .map(String::valueOf).toList();
        assertTrue(required.containsAll(List.of("active", "revoked", "policy_version", "scope")));

        Map<String, Object> scope = (Map<String, Object>) properties.get("scope");
        Map<String, Object> scopeProperties = (Map<String, Object>) scope.get("properties");
        assertEquals(List.of("workspace_path", "allowed_tools"),
                scopeProperties.keySet().stream().map(String::valueOf).toList(),
                "scope 只允许 workspace_path/allowed_tools（不返回其他内容/密钥）");

        assertEquals(Boolean.TRUE, ((Map<String, Object>) properties.get("revoked_at")).get("nullable"));
    }
}