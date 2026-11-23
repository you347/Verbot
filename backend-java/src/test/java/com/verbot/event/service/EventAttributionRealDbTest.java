package com.verbot.event.service;

import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-7 V-3 事件归属真库只读验收（真实 MySQL dev 库 3307；连不上/数据缺失时
 * JUnit Assumption 跳过，报告如实记「未实测」，不用 H2 冒充）。
 *
 * <p><b>只读纪律</b>：只执行 {@code SELECT}（经 {@link EventQueryService}），
 * 不插入/更新/删除任何业务数据。</p>
 *
 * <p><b>对账对象</b>：G-B2 真后端 E2E 任务 {@code 10714171343}（user 1）与
 * 直接子任务 {@code 10714171344/10714171345} 的既有 canonical 事件：</p>
 * <ol>
 *   <li>子任务事件读侧带 {@code parent_task_id=343}、{@code parent_agent_id=父任务 agent}、
 *       {@code agent_run_id=run_id}；</li>
 *   <li>父任务事件 {@code parent_task_id/parent_agent_id=null}（顶层不伪造）；</li>
 *   <li>无 run_id 的运营事件（如 created）{@code agent_run_id=null}（legacy 不伪造）。</li>
 * </ol>
 */
class EventAttributionRealDbTest {

    private static final long E2E_PARENT = 10714171343L;

    private static final long E2E_CHILD_A = 10714171344L;

    private static final long E2E_CHILD_B = 10714171345L;

    private static JdbcTemplate jdbc;

    private static EventQueryService queryService;

    private static volatile boolean dbAvailable;

    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        String host = envOrDefault("MYSQL_HOST", "localhost");
        String port = envOrDefault("MYSQL_PORT", "3307");
        String user = envOrDefault("MYSQL_USERNAME", "root");
        String password = envOrDefault("MYSQL_PASSWORD", "verbot123");
        String url = "jdbc:mysql://" + host + ":" + port + "/verbot"
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
        try {
            DriverManagerDataSource dataSource = new DriverManagerDataSource(url, user, password);
            dataSource.setDriverClassName("com.mysql.cj.jdbc.Driver");
            JdbcTemplate jdbcTemplate = new JdbcTemplate(dataSource);
            jdbcTemplate.queryForObject("SELECT 1", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM task_events", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM tasks", Integer.class);

            jdbc = jdbcTemplate;
            queryService = new EventQueryService(jdbcTemplate, new ObjectMapper());
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真库 E2E V-3：子任务事件带 parent/agent_run_id；父事件 parent 为 null；legacy 不伪造")
    void realDb_e2eTask_eventAttribution() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        List<Map<String, Object>> parentRows = jdbc.queryForList(
                "SELECT user_id, agent_id FROM tasks WHERE id = ?", E2E_PARENT);
        assumeTrue(!parentRows.isEmpty(), "E2E 任务 " + E2E_PARENT + " 不存在，未实测");
        long owner = ((Number) parentRows.get(0).get("user_id")).longValue();
        assumeTrue(owner == 1L, "E2E 任务 owner 不是 user 1（实际 " + owner + "），未实测");
        long parentAgentId = ((Number) parentRows.get(0).get("agent_id")).longValue();

        EventPageData parentPage = queryService.listTaskEvents(
                owner, String.valueOf(E2E_PARENT), null, "500", null);
        assertTrue(!parentPage.getEvents().isEmpty(), "E2E 父任务应已有 canonical 事件");
        boolean parentHasRunEvent = false;
        for (EventItem event : parentPage.getEvents()) {
            assertNull(event.getParentTaskId(), "父任务事件 parent_task_id 必须为 null");
            assertNull(event.getParentAgentId(), "父任务事件 parent_agent_id 必须为 null");
            assertEquals(event.getRunId(), event.getAgentRunId(),
                    "agent_run_id 必须镜像 run_id（父任务事件）");
            parentHasRunEvent |= event.getRunId() != null;
        }
        assertTrue(parentHasRunEvent, "父任务事件应含带 run_id 的 run_* 事件");

        for (long childId : new long[]{E2E_CHILD_A, E2E_CHILD_B}) {
            EventPageData page = queryService.listTaskEvents(
                    owner, String.valueOf(childId), null, "500", null);
            assertTrue(!page.getEvents().isEmpty(),
                    "E2E 子任务 " + childId + " 应已有 canonical 事件");
            boolean sawLegacyNoRun = false;
            for (EventItem event : page.getEvents()) {
                assertEquals(E2E_PARENT, event.getParentTaskId(),
                        "子任务事件 parent_task_id 必须由 tasks 读侧派生（task " + childId + "）");
                assertEquals(parentAgentId, event.getParentAgentId(),
                        "子任务事件 parent_agent_id 必须取父任务 agent（task " + childId + "）");
                assertEquals(event.getRunId(), event.getAgentRunId(),
                        "agent_run_id 必须镜像 run_id（task " + childId + "）");
                if (event.getRunId() == null) {
                    sawLegacyNoRun = true;
                    assertNull(event.getAgentRunId(), "无 run 事件不得伪造 agent_run_id");
                }
            }
            assertTrue(sawLegacyNoRun,
                    "子任务事件应含无 run_id 的运营事件（如 created），验证不伪造");
            System.out.printf("WB-7 E2E events: task=%d count=%d%n",
                    childId, page.getEvents().size());
        }
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}