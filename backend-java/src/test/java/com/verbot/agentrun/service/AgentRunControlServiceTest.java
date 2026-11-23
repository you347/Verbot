package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.service.TaskService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.fasterxml.jackson.annotation.JsonInclude;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link AgentRunControlService} 单元测试（WB-9）。
 *
 * <p>用真实 {@link AgentRunQueryService}（mock JdbcTemplate）验证 run_id 反查 →
 * 调用既有 {@link TaskService#stop(long)} 的完整链路：运行中透传 {@code cancelled}、
 * 终态 40001 原样抛出（不吞、不新增状态）、不存在/越权 404 且不调用 stop、
 * 非法 run_id 400 且不查库/不调 stop、未登录 401；以及响应 JSON 形状。
 * 真库 run_id 反查见 {@code AgentRunControlRealDbTest}，既有 stop 语义回归见
 * {@code TaskServiceImplTest#stop_*}。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentRunControlServiceTest {

    private static final long OWNER = 7L;

    private static final long TASK_ID = 10714171343L;

    private static final long CHILD_TASK_ID = 10714171344L;

    private static final String RUN_ID = "0c832891-f5c9-4a0c-9a2b-ce895426e3ee";

    private static final String CHILD_RUN_ID = "1a455e3a-8e32-4c44-9a9a-95c03eec230a";

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private TaskService taskService;

    private AgentRunControlService service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        service = new AgentRunControlService(new AgentRunQueryService(jdbcTemplate), taskService);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(OWNER);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    // ------------------------------------------------------------------
    // stop：运行中 / 终态 / 归属 / 参数 / 登录
    // ------------------------------------------------------------------

    @Test
    @DisplayName("运行中：run_id 反查 task 后调用既有 stop，透传 cancelled 与 task_id")
    void stop_running_passesThroughExistingStop() {
        stubRunRows(runRow(TASK_ID, null, null, RUN_ID));
        when(taskService.stop(TASK_ID))
                .thenReturn(new TaskStopData(TASK_ID, "cancelled", LocalDateTime.now(), "已下发停止指令"));

        AgentRunStopData data = service.stopAgentRun(OWNER, RUN_ID);

        assertEquals(RUN_ID, data.getAgentRunId());
        assertEquals(TASK_ID, data.getTaskId());
        assertEquals("cancelled", data.getStatus());
        verify(taskService).stop(TASK_ID);
        verifyNoMoreInteractions(taskService);
    }

    @Test
    @DisplayName("子任务 run：停止的是子任务本身（task_id 来自 task_runs.task_id）")
    void stop_childRun_stopsChildTaskOnly() {
        stubRunRows(runRow(CHILD_TASK_ID, TASK_ID, 1L, CHILD_RUN_ID));
        when(taskService.stop(CHILD_TASK_ID))
                .thenReturn(new TaskStopData(CHILD_TASK_ID, "cancelled", LocalDateTime.now(), "已下发停止指令"));

        AgentRunStopData data = service.stopAgentRun(OWNER, CHILD_RUN_ID);

        assertEquals(CHILD_TASK_ID, data.getTaskId());
        verify(taskService).stop(CHILD_TASK_ID);
        verify(taskService, never()).stop(TASK_ID);
    }

    @Test
    @DisplayName("终态：既有 stop 抛 40001 原样透传（不吞、不新增状态、不调二次写）")
    void stop_terminal_propagates40001() {
        stubRunRows(runRow(TASK_ID, null, null, RUN_ID));
        when(taskService.stop(TASK_ID)).thenThrow(
                new BusinessException(ResultCode.PARAM_INVALID, "任务已结束（done），无需停止"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.stopAgentRun(OWNER, RUN_ID));

        assertEquals(40001, ex.getCode());
        assertTrue(ex.getMessage().contains("已结束"));
        verify(taskService).stop(TASK_ID);
        verifyNoMoreInteractions(taskService);
    }

    @Test
    @DisplayName("不存在/越权/软删：反查空行 40401，且不调用 stop")
    void stop_missingOrForeign_404_noStop() {
        stubRunRows();

        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.stopAgentRun(OWNER, RUN_ID)).getCode());
        verify(taskService, never()).stop(anyLong());
    }

    @Test
    @DisplayName("run_id 非法：40001，且不查库、不调 stop")
    void stop_invalidRunId_400() {
        for (String bad : new String[]{"abc", "", " ", RUN_ID + "x", "not-a-uuid"}) {
            assertEquals(40001, assertThrows(BusinessException.class,
                    () -> service.stopAgentRun(bad)).getCode(), "run_id=" + bad);
        }
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
        verify(taskService, never()).stop(anyLong());
    }

    @Test
    @DisplayName("未登录：40101，且不查库、不调 stop")
    void stop_notLoggedIn_401() {
        stpUtilMock.when(StpUtil::getLoginIdAsLong)
                .thenThrow(new NotLoginException(NotLoginException.NOT_TOKEN, null, "login"));

        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service.stopAgentRun(RUN_ID)).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
        verify(taskService, never()).stop(anyLong());
    }

    // ------------------------------------------------------------------
    // JSON 形状
    // ------------------------------------------------------------------

    @Test
    @DisplayName("JSON 形状：agent_run_id/task_id/status，snake_case 且顺序稳定")
    void jsonShape_snakeCase() {
        JsonMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
                .build();

        AgentRunStopData data = new AgentRunStopData(RUN_ID, TASK_ID, "cancelled");
        JsonNode json = mapper.readTree(mapper.writeValueAsString(data));

        assertEquals(List.of("agent_run_id", "task_id", "status"),
                List.copyOf(json.propertyNames()));
        assertEquals(RUN_ID, json.get("agent_run_id").asText());
        assertEquals(TASK_ID, json.get("task_id").asLong());
        assertEquals("cancelled", json.get("status").asText());
    }

    // ------------------------------------------------------------------
    // 辅助
    // ------------------------------------------------------------------

    @SafeVarargs
    private final void stubRunRows(Map<String, Object>... rows) {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(rows));
    }

    /** 与 SELECT_RUN_BY_ID 列别名一一对应的投影行。 */
    private static Map<String, Object> runRow(long taskId, Long parentTaskId,
                                              Long parentAgentId, String runId) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("task_id", taskId);
        row.put("parent_task_id", parentTaskId);
        row.put("parent_agent_id", parentAgentId);
        row.put("agent_id", 1L);
        row.put("agent_name", "百炼助手");
        row.put("status", "executing");
        row.put("workspace_path", "C:/Users/Lenovo/Desktop/Verbot/demo-workspace");
        row.put("summary", null);
        row.put("run_id", runId);
        row.put("run_state", "running");
        row.put("attempt_no", 1);
        row.put("started_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 23, 18, 27, 6)));
        row.put("ended_at", null);
        row.put("ended_reason", null);
        return row;
    }
}