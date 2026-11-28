package com.verbot.tool.ledger.controller;

import com.verbot.event.service.EventRegistry;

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
 * C3-J 契约对拍（不依赖 DB）：{@code contracts/openapi/java-api.yaml} 的 ledger 端点/字段、
 * {@code contracts/events/canonical-events.yaml} 的两个事件、C3-P 客户端前缀。
 *
 * <p>任何一侧漂移都会红：端点路径/operationId/tag/internalKey、schema 必填字段、
 * Java DTO 字段（snake_case 输出）、事件 producer/critical/status/semantic_key/payload。</p>
 */
class ToolLedgerContractTest {

    private static final Path OPENAPI = Paths.get("..", "contracts", "openapi", "java-api.yaml");

    private static final Path EVENTS = Paths.get("..", "contracts", "events", "canonical-events.yaml");

    private static final Path PY_CLIENT = Paths.get("..", "ai-python", "app", "core", "tool_ledger.py");

    @SuppressWarnings("unchecked")
    private static Map<String, Object> load(Path path) throws Exception {
        assertTrue(Files.exists(path), "契约文件不存在：" + path.toAbsolutePath());
        try (InputStream in = Files.newInputStream(path)) {
            Map<String, Object> root = new Yaml().load(in);
            assertNotNull(root);
            return root;
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> operation(Map<String, Object> root, String path, String method) {
        Map<String, Object> paths = (Map<String, Object>) root.get("paths");
        Map<String, Object> item = (Map<String, Object>) paths.get(path);
        assertNotNull(item, "契约缺少路径：" + path);
        Map<String, Object> operation = (Map<String, Object>) item.get(method);
        assertNotNull(operation, "契约缺少 " + method.toUpperCase() + " " + path);
        return operation;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> schema(Map<String, Object> root, String name) {
        Map<String, Object> components = (Map<String, Object>) root.get("components");
        Map<String, Object> schemas = (Map<String, Object>) components.get("schemas");
        Map<String, Object> schema = (Map<String, Object>) schemas.get(name);
        assertNotNull(schema, "契约缺少 schema：" + name);
        return schema;
    }

    @SuppressWarnings("unchecked")
    private static List<String> required(Map<String, Object> schema) {
        return ((List<?>) schema.get("required")).stream().map(String::valueOf).toList();
    }

    @Test
    @DisplayName("端点冻结：5 个 internal ledger 端点、operationId、tag=ledger、internalKey")
    @SuppressWarnings("unchecked")
    void endpointsFrozen() throws Exception {
        Map<String, Object> root = load(OPENAPI);
        Map<String, String[]> expected = new LinkedHashMap<>();
        expected.put("/api/v1/internal/tool-executions#post", new String[]{
                "internalCreateToolExecution"});
        expected.put("/api/v1/internal/tool-executions#get", new String[]{
                "internalListToolExecutions"});
        expected.put("/api/v1/internal/tool-executions/{execution_id}/attempts#post",
                new String[]{"internalStartToolAttempt"});
        expected.put("/api/v1/internal/tool-executions/{execution_id}/attempts/{attempt_no}#put",
                new String[]{"internalFinishToolAttempt"});
        expected.put("/api/v1/internal/tool-executions/{execution_id}/finish#put",
                new String[]{"internalFinishToolExecution"});
        for (Map.Entry<String, String[]> entry : expected.entrySet()) {
            String[] parts = entry.getKey().split("#");
            Map<String, Object> operation = operation(root, parts[0], parts[1]);
            assertEquals(entry.getValue()[0], operation.get("operationId"), entry.getKey());
            assertTrue(((List<?>) operation.get("tags")).contains("ledger"), entry.getKey());
            List<Map<String, Object>> security = (List<Map<String, Object>>) operation.get("security");
            assertNotNull(security, entry.getKey() + " 必须显式声明 internalKey");
            assertTrue(security.stream().anyMatch(item -> item.containsKey("internalKey")),
                    entry.getKey() + " 必须使用 X-Internal-Key");
        }
    }

    @Test
    @DisplayName("schema 对拍：ToolExecution/ToolAttempt 必填字段 + 请求体字段 + 列表包装")
    @SuppressWarnings("unchecked")
    void schemasAlignWithJavaDtos() throws Exception {
        Map<String, Object> root = load(OPENAPI);

        Map<String, Object> execution = schema(root, "ToolExecution");
        List<String> executionRequired = required(execution);
        assertEquals(List.of("execution_id", "idempotency_key", "task_id", "step_order",
                "tool_call_id", "tool", "args_hash", "args_preview", "retry_mode",
                "max_attempts", "state", "attempt_count", "created_at", "updated_at"),
                executionRequired);
        Map<String, Object> executionProps = (Map<String, Object>) execution.get("properties");
        for (String field : List.of("execution_id", "idempotency_key", "task_id", "run_id",
                "step_order", "tool_call_id", "tool", "args_hash", "args_preview", "retry_mode",
                "max_attempts", "state", "attempt_count", "result_ref", "error_class",
                "error_code", "error_message", "created_at", "updated_at", "finished_at")) {
            assertTrue(executionProps.containsKey(field), "ToolExecution 缺少字段 " + field);
        }

        Map<String, Object> attempt = schema(root, "ToolAttempt");
        assertEquals(List.of("attempt_id", "execution_id", "attempt_no", "state"),
                required(attempt));
        Map<String, Object> attemptProps = (Map<String, Object>) attempt.get("properties");
        for (String field : List.of("attempt_id", "execution_id", "attempt_no", "state",
                "worker_id", "fencing_token", "started_at", "finished_at", "duration_ms",
                "error_class", "result_ref")) {
            assertTrue(attemptProps.containsKey(field), "ToolAttempt 缺少字段 " + field);
        }

        Map<String, Object> create = schema(root, "InternalToolExecutionCreateRequest");
        assertEquals(List.of("task_id", "step_order", "tool_call_id", "tool", "idempotency_key",
                "args_hash"), required(create));
        Map<String, Object> createProps = (Map<String, Object>) create.get("properties");
        for (String field : List.of("task_id", "run_id", "step_order", "tool_call_id", "tool",
                "idempotency_key", "args_hash", "args_preview", "retry_mode", "max_attempts")) {
            assertTrue(createProps.containsKey(field), "CreateRequest 缺少字段 " + field);
        }
        assertTrue(!createProps.containsKey("user_id"), "归属不得由客户端上报（无 user_id）");
        assertTrue(!createProps.containsKey("agent_id"), "归属不得由客户端上报（无 agent_id）");

        assertEquals(List.of("attempt_no"),
                required(schema(root, "InternalToolAttemptStartRequest")));
        assertEquals(List.of("state"), required(schema(root, "InternalToolAttemptFinishRequest")));
        assertEquals(List.of("state"), required(schema(root, "InternalToolExecutionFinishRequest")));

        Map<String, Object> listData = schema(root, "InternalToolExecutionListData");
        assertEquals(List.of("executions"), required(listData));

        Map<String, Object> executionState = schema(root, "ToolExecutionState");
        assertEquals(List.of("pending", "running", "succeeded", "failed", "unknown", "retry_wait"),
                executionState.get("enum"));
        Map<String, Object> attemptState = schema(root, "ToolAttemptState");
        assertEquals(List.of("running", "succeeded", "failed", "unknown"),
                attemptState.get("enum"));
    }

    @Test
    @DisplayName("事件对拍：tool_retry_scheduled/tool_execution_unknown 与 EventRegistry 一致")
    void eventsAlignWithRegistry() throws Exception {
        Map<String, Object> root = load(EVENTS);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) root.get("events");
        Map<String, Map<String, Object>> byName = new LinkedHashMap<>();
        for (Map<String, Object> event : events) {
            byName.put(String.valueOf(event.get("name")), event);
        }
        for (String name : List.of("tool_retry_scheduled", "tool_execution_unknown")) {
            Map<String, Object> yaml = byName.get(name);
            assertNotNull(yaml, "YAML 缺少事件 " + name);
            EventRegistry.EventSpec spec = EventRegistry.spec(name);
            assertNotNull(spec, "EventRegistry 未登记事件 " + name);
            assertEquals(spec.producer().code(), yaml.get("producer"), name);
            assertEquals(spec.critical(), yaml.get("critical"), name);
            assertEquals(spec.status().code(), yaml.get("status"), name);
            assertEquals(spec.semanticKey(), yaml.get("semantic_key"), name);
            assertEquals(spec.payloadRequired(), yaml.get("payload_required"), name);
        }
        assertEquals(false, byName.get("tool_retry_scheduled").get("critical"));
        assertEquals(true, byName.get("tool_execution_unknown").get("critical"));
    }

    @Test
    @DisplayName("C3-P 客户端前缀与 Java 路由一致：/api/v1/internal/tool-executions")
    void pythonClientPrefixAligned() throws Exception {
        assertTrue(Files.exists(PY_CLIENT), "C3-P 客户端不存在：" + PY_CLIENT.toAbsolutePath());
        String source = Files.readString(PY_CLIENT);
        assertTrue(source.contains(
                        "\"/api/v1/internal/tool-executions\""),
                "C3-P 客户端前缀漂移");
        assertTrue(source.contains("X-Internal-Key"), "客户端必须使用 X-Internal-Key");
    }
}