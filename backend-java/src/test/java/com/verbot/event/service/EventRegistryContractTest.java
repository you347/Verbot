package com.verbot.event.service;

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
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link EventRegistry} 常量与 {@code contracts/events/canonical-events.yaml} 对拍（WB-3b · AG-6 D9）。
 *
 * <p>运行时不在线解析 YAML；本测试把机器契约与代码常量逐条比较，任何一侧漂移都会红。
 * 工作目录为 {@code backend-java}（Maven surefire 默认），契约文件在 {@code ../contracts}。</p>
 */
class EventRegistryContractTest {

    private static final Path CONTRACT = Paths.get("..", "contracts", "events", "canonical-events.yaml");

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
    @DisplayName("YAML 与 Java EventRegistry 逐条对拍：name/producer/critical/status/payload_required")
    void registryMatchesYaml() throws Exception {
        Map<String, Object> root = loadContract();
        assertEquals(1, ((Number) root.get("version")).intValue(), "registry 版本");
        assertEquals(EventRegistry.SCHEMA_VERSION,
                ((Number) root.get("schema_version")).intValue(), "schema_version");

        List<Map<String, Object>> yamlEvents = (List<Map<String, Object>>) root.get("events");
        assertNotNull(yamlEvents);
        assertEquals(EventRegistry.catalog().size(), yamlEvents.size(),
                "YAML 与 Java 登记条数不一致");

        Map<String, Map<String, Object>> yamlByName = new LinkedHashMap<>();
        for (Map<String, Object> item : yamlEvents) {
            yamlByName.put(String.valueOf(item.get("name")), item);
        }

        for (EventRegistry.EventSpec spec : EventRegistry.catalog()) {
            Map<String, Object> yaml = yamlByName.get(spec.name());
            assertNotNull(yaml, "YAML 缺少事件类型：" + spec.name());
            assertEquals(spec.producer().code(), yaml.get("producer"),
                    "producer 漂移：" + spec.name());
            assertEquals(spec.critical(), yaml.get("critical"),
                    "critical 漂移：" + spec.name());
            assertEquals(spec.status().code(), yaml.get("status"),
                    "status 漂移：" + spec.name());
            assertEquals(spec.semanticKey(), yaml.get("semantic_key"),
                    "semantic_key 漂移：" + spec.name());
            assertEquals(spec.payloadRequired(), yaml.get("payload_required"),
                    "payload_required 漂移：" + spec.name());
            assertEquals(spec.sensitivity(), yaml.get("sensitivity"),
                    "sensitivity 漂移：" + spec.name());
            assertTrue(spec.name().length() <= 32, "event_type 必须 ≤32 字符：" + spec.name());
        }
    }

    @Test
    @DisplayName("关键级别：非关键仅 session_opened/notification_sent/cost_summarized/message_ws_only + H3A-J 5 个 job 事件 + C3-J tool_retry_scheduled + autonomy 4 个非关键事件 + K2-MEMORY memory_recalled")
    void nonCriticalSetIsExplicit() {
        List<String> nonCritical = EventRegistry.catalog().stream()
                .filter(spec -> !spec.critical())
                .map(EventRegistry.EventSpec::name)
                .sorted()
                .toList();
        // H3A-J：job_queued/job_started/job_cancel_requested/job_unknown/job_retry_requested
        // 按契约 critical=false，其余 5 个 job_* 为关键事件；C3-J：tool_retry_scheduled 为非关键，
        // tool_execution_unknown 为关键事件（同事务 fail-closed）。
        // K-J1/K-J2：inbox_received/inbox_deduplicated/outbox_queued/outbox_failed 按 K-C
        // 契约为非关键；goal_* 与 inbox_dropped/inbox_decided/outbox_sent/outbox_dead 为关键。
        // K2-MEMORY：memory_recalled 为旁路可观测事件（失败不阻断任务），按非关键上报。
        // W3.3：context_compacted 同为旁路可观测事件（压缩失败 fail-open 且不发事件）。
        // Agent 预算：context_budget_applied 同属旁路可观测事件（压不到目标时 fail-open 且不发事件）。
        // 名单必须显式，防止后续实现卡私自把事件降级为非关键。
        assertEquals(List.of("context_budget_applied", "context_compacted", "cost_summarized", "inbox_deduplicated",
                        "inbox_received",
                        "job_cancel_requested", "job_queued", "job_retry_requested", "job_started",
                        "job_unknown", "memory_feedback_applied", "memory_recalled", "message_ws_only",
                        "notification_sent", "outbox_failed", "outbox_queued", "reflection_completed",
                        "session_opened", "skill_draft_created", "tool_retry_scheduled"),
                nonCritical);
        assertTrue(EventRegistry.isCritical("unknown-event-type"), "未登记类型按关键处理（fail-closed）");
        assertFalse(EventRegistry.isCritical("notification_sent"));
    }
}