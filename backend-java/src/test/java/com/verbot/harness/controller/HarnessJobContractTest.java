package com.verbot.harness.controller;

import com.verbot.harness.dto.JobPublic;
import com.verbot.harness.dto.JobRetryData;
import com.verbot.harness.dto.internal.InternalJob;
import com.verbot.harness.dto.internal.InternalJobClaimData;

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
import java.util.Set;
import java.util.TreeSet;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H3A-J 契约对拍（{@code contracts/openapi/java-api.yaml} 的 job tag）。
 *
 * <p>按 {@code MandateInternalContractTest} 的模式用 SnakeYAML 读契约，冻结：
 * 8 个端点（4 公共 + 4 内部写 + 2 内部读的路径/方法）、内部端点必须 internalKey、
 * 公共 DTO 不得含内部字段、JobOutputData/JobState 字段集合。任何一侧漂移都会红。</p>
 */
class HarnessJobContractTest {

    private static final Path CONTRACT = Paths.get("..", "contracts", "openapi", "java-api.yaml");

    @SuppressWarnings("unchecked")
    private static Map<String, Object> loadContract() throws Exception {
        assertTrue(Files.exists(CONTRACT), "契约文件不存在：" + CONTRACT.toAbsolutePath());
        try (InputStream in = Files.newInputStream(CONTRACT)) {
            Map<String, Object> root = new Yaml().load(in);
            assertNotNull(root);
            return root;
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> paths(Map<String, Object> root) {
        Map<String, Object> paths = (Map<String, Object>) root.get("paths");
        assertNotNull(paths);
        return paths;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> operation(Map<String, Object> root, String path, String method) {
        Map<String, Object> item = (Map<String, Object>) paths(root).get(path);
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

    @Test
    @DisplayName("端点冻结：公共 5 个 + 内部 6 个，方法与 operationId 一致")
    void endpointsFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, String> expected = new LinkedHashMap<>();
        expected.put("/api/v1/jobs#get", "listJobs");
        expected.put("/api/v1/jobs/{job_id}#get", "getJob");
        expected.put("/api/v1/jobs/{job_id}/output#get", "getJobOutput");
        expected.put("/api/v1/jobs/{job_id}/cancel#post", "cancelJob");
        expected.put("/api/v1/jobs/{job_id}/retry#post", "retryJob");
        expected.put("/api/v1/internal/harness/jobs#post", "internalCreateHarnessJob");
        expected.put("/api/v1/internal/harness/jobs#get", "internalListHarnessJobs");
        expected.put("/api/v1/internal/harness/jobs/{job_id}/claim#post", "internalClaimHarnessJob");
        expected.put("/api/v1/internal/harness/jobs/{job_id}/heartbeat#put",
                "internalHeartbeatHarnessJob");
        expected.put("/api/v1/internal/harness/jobs/{job_id}/result#put",
                "internalReportHarnessJobResult");
        expected.put("/api/v1/internal/harness/jobs/{job_id}/cancel#post",
                "internalConfirmHarnessJobCancel");
        for (Map.Entry<String, String> entry : expected.entrySet()) {
            String[] parts = entry.getKey().split("#");
            Map<String, Object> operation = operation(root, parts[0], parts[1]);
            assertEquals(entry.getValue(), operation.get("operationId"), entry.getKey());
            assertTrue(((List<?>) operation.get("tags")).contains("job"), entry.getKey());
        }
    }

    @Test
    @DisplayName("鉴权冻结：内部端点 internalKey；公共端点走全局 bearerAuth")
    @SuppressWarnings("unchecked")
    void securityFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        for (String[] internal : List.of(
                new String[]{"/api/v1/internal/harness/jobs", "post"},
                new String[]{"/api/v1/internal/harness/jobs", "get"},
                new String[]{"/api/v1/internal/harness/jobs/{job_id}/claim", "post"},
                new String[]{"/api/v1/internal/harness/jobs/{job_id}/heartbeat", "put"},
                new String[]{"/api/v1/internal/harness/jobs/{job_id}/result", "put"},
                new String[]{"/api/v1/internal/harness/jobs/{job_id}/cancel", "post"})) {
            Map<String, Object> operation = operation(root, internal[0], internal[1]);
            List<Map<String, Object>> security = (List<Map<String, Object>>) operation.get("security");
            assertNotNull(security, internal[0] + " 必须显式声明 internalKey");
            assertTrue(security.stream().anyMatch(entry -> entry.containsKey("internalKey")),
                    internal[0] + " 必须使用 internalKey（X-Internal-Key）");
        }
        List<Map<String, Object>> global = (List<Map<String, Object>>) root.get("security");
        assertNotNull(global);
        assertTrue(global.stream().anyMatch(entry -> entry.containsKey("bearerAuth")),
                "公共端点继承全局 bearerAuth");
    }

    @Test
    @DisplayName("公共 DTO 冻结：JobPublic 不含 worker/token/container/spool/lease；列表字段为 jobs")
    @SuppressWarnings("unchecked")
    void publicDtoFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, Object> jobPublic = schema(root, "JobPublic");
        Map<String, Object> properties = (Map<String, Object>) jobPublic.get("properties");
        for (String forbidden : List.of("worker_id", "fencing_token", "container_name",
                "spool_ref", "lease_expires_at", "args_preview", "idempotency_key", "args_hash")) {
            assertFalse(properties.containsKey(forbidden), "JobPublic 不得含内部字段 " + forbidden);
        }
        List<String> required = ((List<?>) jobPublic.get("required")).stream()
                .map(String::valueOf).toList();
        assertTrue(required.containsAll(List.of("job_id", "task_id", "tool", "state", "attempt_no",
                "timeout_seconds", "timed_out", "cancelled", "truncated", "stdout_bytes",
                "stderr_bytes", "created_at")));

        Map<String, Object> listData = schema(root, "JobListData");
        Map<String, Object> listProps = (Map<String, Object>) listData.get("properties");
        assertTrue(listProps.containsKey("jobs"));
        assertTrue(listProps.containsKey("next_cursor"));
        assertFalse(listProps.containsKey("items"), "列表字段必须是 jobs（契约冻结）");

        Map<String, Object> jobState = schema(root, "JobState");
        assertEquals(List.of("queued", "running", "cancel_requested", "succeeded", "failed",
                "timed_out", "cancelled", "cancel_failed", "unknown"), jobState.get("enum"));
    }

    @Test
    @DisplayName("人工 retry 冻结：响应键恰好 200/400/401/404/409/429/503、429/503 schema、JobRetryData 字段")
    @SuppressWarnings("unchecked")
    void retryFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, Object> operation = operation(root, "/api/v1/jobs/{job_id}/retry", "post");
        assertEquals("retryJob", operation.get("operationId"));

        Map<String, Object> responses = (Map<String, Object>) operation.get("responses");
        assertNotNull(responses);
        // 用集合等值冻结：新增/删除任一响应码（含悄悄删掉 429/503）都会变红。
        // 401 是该端点既有声明（登录态接口），不在 M2 新增范围，但必须一起冻结。
        assertEquals(new TreeSet<>(Set.of("200", "400", "401", "404", "409", "429", "503")),
                new TreeSet<>(responses.keySet()),
                "retry 端点响应码集合必须恰好是 {200,400,401,404,409,429,503}");
        assertNotNull(responses.get("409"), "409 语义保持不变");
        for (String status : List.of("429", "503")) {
            Map<String, Object> schema = responseSchema(root, responses, status);
            assertFalse(schema.isEmpty(), status + " 响应 schema 不得为空");
        }

        Map<String, Object> retry = schema(root, "JobRetryData");
        assertEquals(List.of("job", "retried_from", "retry_depth"), retry.get("required"));
        Map<String, Object> retryProps = (Map<String, Object>) retry.get("properties");
        assertEquals(retryProps.keySet().stream().sorted().toList(),
                recordFields(JobRetryData.class).stream().sorted().toList());

        for (Class<?> dto : List.of(JobPublic.class, InternalJob.class, InternalJobClaimData.class)) {
            Map<String, Object> dtoSchema = schema(root, dto.getSimpleName());
            Map<String, Object> props = (Map<String, Object>) dtoSchema.get("properties");
            assertEquals(props.keySet().stream().sorted().toList(),
                    recordFields(dto).stream().sorted().toList(), dto.getSimpleName() + " 字段漂移");
            assertTrue(props.containsKey("retry_of_job_id"));
            assertTrue(props.containsKey("retry_depth"));
        }
    }

    /** 取某个状态码的响应 schema；若为 {@code $ref} 则顺带校验引用不悬空。 */
    @SuppressWarnings("unchecked")
    private static Map<String, Object> responseSchema(
            Map<String, Object> root, Map<String, Object> responses, String status) {
        Map<String, Object> response = (Map<String, Object>) responses.get(status);
        assertNotNull(response, "契约缺少响应：" + status);
        Map<String, Object> content = (Map<String, Object>) response.get("content");
        assertNotNull(content, status + " 必须声明 content");
        Map<String, Object> json = (Map<String, Object>) content.get("application/json");
        assertNotNull(json, status + " 必须声明 application/json 错误响应体");
        Map<String, Object> schema = (Map<String, Object>) json.get("schema");
        assertNotNull(schema, status + " 必须声明 schema");
        String ref = (String) schema.get("$ref");
        if (ref != null) {
            String prefix = "#/components/schemas/";
            assertTrue(ref.startsWith(prefix), status + " schema $ref 必须指向 components.schemas");
            assertNotNull(schema(root, ref.substring(prefix.length())), status + " schema 引用不得悬空");
        }
        return schema;
    }

    private static List<String> recordFields(Class<?> recordType) {
        return List.of(recordType.getRecordComponents()).stream()
                .map(component -> component.getName()
                        .replaceAll("([a-z0-9])([A-Z])", "$1_$2").toLowerCase())
                .toList();
    }

    @Test
    @DisplayName("输出/取消/内部 schema 冻结：max_bytes、410、JobCancelData、结果终态枚举")
    @SuppressWarnings("unchecked")
    void outputAndCancelFrozen() throws Exception {
        Map<String, Object> root = loadContract();
        Map<String, Object> output = schema(root, "JobOutputData");
        List<String> required = ((List<?>) output.get("required")).stream()
                .map(String::valueOf).toList();
        assertEquals(List.of("job_id", "stream", "chunk", "next_cursor", "eof", "truncated",
                "total_bytes"), required);

        Map<String, Object> cancel = schema(root, "JobCancelData");
        List<String> cancelRequired = ((List<?>) cancel.get("required")).stream()
                .map(String::valueOf).toList();
        assertTrue(cancelRequired.containsAll(List.of("job_id", "state", "confirmed")));

        Map<String, Object> result = schema(root, "InternalJobResultRequest");
        Map<String, Object> resultProps = (Map<String, Object>) result.get("properties");
        Map<String, Object> state = (Map<String, Object>) resultProps.get("state");
        assertEquals(List.of("succeeded", "failed", "timed_out", "cancelled", "cancel_failed"),
                state.get("enum"));

        // 输出端点声明 410 + max_bytes 上限
        Map<String, Object> getJobOutput = operation(root, "/api/v1/jobs/{job_id}/output", "get");
        Map<String, Object> responses = (Map<String, Object>) getJobOutput.get("responses");
        assertNotNull(responses.get("410"), "输出端点必须声明 410");
        List<Map<String, Object>> parameters =
                (List<Map<String, Object>>) getJobOutput.get("parameters");
        Map<String, Object> maxBytes = parameters.stream()
                .filter(p -> "max_bytes".equals(p.get("name")))
                .findFirst().orElse(null);
        assertNotNull(maxBytes);
        Map<String, Object> maxBytesSchema = (Map<String, Object>) maxBytes.get("schema");
        assertEquals(1, ((Number) maxBytesSchema.get("minimum")).intValue());
        assertEquals(65536, ((Number) maxBytesSchema.get("maximum")).intValue());
    }
}