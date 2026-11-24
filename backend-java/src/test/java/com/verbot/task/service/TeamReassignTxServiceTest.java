package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-17 · 团队改派事务单测（Mockito；不连 MySQL）。
 *
 * <p>覆盖：replay（同一指纹）不重复建、不同请求 409、父/成员/run 状态拒绝、
 * 预算复查、成功时新子任务 + run + mandate(origin_ref) 一次事务落库；
 * 真库行为见 {@link TeamReassignRealDbTest}。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamReassignTxServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private JdbcTemplate jdbcTemplate;

    private TeamReassignTxService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = new TeamReassignTxService(taskMapper, taskRunService, taskMandateService,
                jdbcTemplate);
        lenient().when(jdbcTemplate.queryForObject(anyString(), eq(Long.class),
                any(Object[].class))).thenReturn(0L);
        lenient().when(jdbcTemplate.queryForObject(contains("MAX(attempt_no)"),
                eq(Integer.class), any(Object[].class))).thenReturn(1);
        lenient().when(taskMapper.insert(any(Task.class))).thenAnswer(invocation -> {
            ((Task) invocation.getArgument(0)).setId(7001L);
            return 1;
        });
        TaskRun run = new TaskRun();
        run.setRunId("run-new");
        run.setTaskId(7001L);
        run.setState("pending");
        lenient().when(taskRunService.startRun(any(Task.class))).thenReturn(run);
    }

    private static Task task(long id, Long parentId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setSessionId("wb17-session");
        task.setWorkspacePath("/tmp");
        task.setStatus(status);
        task.setParentTaskId(parentId);
        return task;
    }

    private static TeamReassignPrepared prepared(String fingerprint) {
        return new TeamReassignPrepared(1L, task(10L, null, "executing"),
                task(11L, 10L, "error"), "run-original", 5L, "成员新输入", 800, true,
                List.of("file_read"), "workspace_write", fingerprint);
    }

    private void stubParentRow(Integer budget, String status, Long parentTaskId) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 10L);
        row.put("parent_task_id", parentTaskId);
        row.put("is_deleted", 0);
        row.put("user_id", 1L);
        row.put("token_budget", budget);
        row.put("status", status);
        lenient().when(jdbcTemplate.queryForList(contains("FOR UPDATE"), any(Object[].class)))
                .thenReturn(List.of(row));
    }

    private void stubReplacedRow(String status) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("parent_task_id", 10L);
        row.put("is_deleted", 0);
        row.put("status", status);
        lenient().when(jdbcTemplate.queryForList(
                        contains("SELECT parent_task_id, is_deleted, status FROM tasks"),
                        any(Object[].class)))
                .thenReturn(List.of(row));
    }

    private void stubEndedRun(int attempt) {
        TaskRun run = new TaskRun();
        run.setRunId("run-original");
        run.setTaskId(11L);
        run.setAttemptNo(attempt);
        run.setState("ended");
        lenient().when(taskRunService.findByRunIdAndTaskId("run-original", 11L)).thenReturn(run);
    }

    @Test
    @DisplayName("V-5：同一 (parent, replaced_run, 指纹) 重放 → 不新建，replayed=true")
    void replaySameFingerprint() {
        stubParentRow(5000, "executing", null);
        Map<String, Object> replay = new LinkedHashMap<>();
        replay.put("origin_ref", "reassign:run-original:run-existing:abcdef1234567890");
        replay.put("task_id", 7001L);
        when(jdbcTemplate.queryForList(contains("m.origin_ref"), any(Object[].class)))
                .thenReturn(List.of(replay));

        TeamReassignData data = service.prepare(prepared("abcdef1234567890deadbeef"));

        assertTrue(data.getReplayed());
        assertEquals(7001L, data.getNewTaskId());
        assertEquals("run-existing", data.getNewAgentRunId());
        assertEquals("run-original", data.getReplacedRunId());
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskRunService, never()).startRun(any(Task.class));
    }

    @Test
    @DisplayName("V-5：同一 replaced run 的不同请求 → reassign_conflict（409）")
    void replayConflict() {
        stubParentRow(5000, "executing", null);
        Map<String, Object> replay = new LinkedHashMap<>();
        replay.put("origin_ref", "reassign:run-original:run-existing:ffffffffffffffff");
        replay.put("task_id", 7001L);
        when(jdbcTemplate.queryForList(contains("m.origin_ref"), any(Object[].class)))
                .thenReturn(List.of(replay));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("abcdef1234567890deadbeef")));
        assertEquals("reassign_conflict", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-5：父任务归属不符 → 404（40401），零落库")
    void ownerMismatch() {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 10L);
        row.put("parent_task_id", null);
        row.put("is_deleted", 0);
        row.put("user_id", 2L);
        row.put("token_budget", 5000);
        row.put("status", "executing");
        when(jdbcTemplate.queryForList(contains("FOR UPDATE"), any(Object[].class)))
                .thenReturn(List.of(row));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.prepare(prepared("fp-owner")));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-3：父任务终态 → parent_state_invalid（409），零落库")
    void parentTerminal() {
        stubParentRow(5000, "error", null);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("fp-parent-terminal")));
        assertEquals("parent_state_invalid", ex.getReasonCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-3：被替换成员 done → member_state_invalid（409）")
    void memberDone() {
        stubParentRow(5000, "executing", null);
        stubReplacedRow("done");
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("fp-done")));
        assertEquals("member_state_invalid", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-3：旧 run 运行中 → member_run_active（409，不自动停止）")
    void runActive() {
        stubParentRow(5000, "executing", null);
        stubReplacedRow("executing");
        TaskRun run = new TaskRun();
        run.setRunId("run-original");
        run.setTaskId(11L);
        run.setAttemptNo(1);
        run.setState("running");
        when(taskRunService.findByRunIdAndTaskId("run-original", 11L)).thenReturn(run);

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("fp-active")));
        assertEquals("member_run_active", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
    }

    @Test
    @DisplayName("V-3：预算超父剩余 → budget_exhausted（409），零落库")
    void budgetExceeded() {
        stubParentRow(1000, "executing", null);
        stubReplacedRow("error");
        stubEndedRun(1);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), any(Object[].class)))
                .thenReturn(500L);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("fp-budget")));
        assertEquals("budget_exhausted", ex.getReasonCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-1：旧成员预算仍占用（未用不回收）→ 已分配 1000/父 1000 时改派拒绝")
    void allocatedOldBudgetNotReclaimed() {
        stubParentRow(1000, "executing", null);
        stubReplacedRow("error");
        stubEndedRun(1);
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class),
                any(Object[].class))).thenReturn(0L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class),
                any(Object[].class))).thenReturn(1000L);

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.prepare(prepared("fp-old-budget")));

        assertEquals("budget_exhausted", ex.getReasonCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-3：成功 → 新子任务 + run + mandate(origin_ref 引用被替换 run)")
    void successCreatesChildRunMandate() {
        stubParentRow(5000, "executing", null);
        stubReplacedRow("error");
        stubEndedRun(1);

        TeamReassignData data = service.prepare(prepared("abcdef1234567890deadbeef"));

        assertFalse(data.getReplayed());
        assertEquals(7001L, data.getNewTaskId());
        assertEquals("run-new", data.getNewAgentRunId());
        assertEquals("run-original", data.getReplacedRunId());
        ArgumentCaptor<Task> childCaptor = ArgumentCaptor.forClass(Task.class);
        verify(taskMapper).insert(childCaptor.capture());
        Task child = childCaptor.getValue();
        assertEquals(10L, child.getParentTaskId());
        assertEquals(5L, child.getAgentId());
        assertEquals(800, child.getTokenBudget());
        assertEquals("created", child.getStatus());
        assertEquals("成员新输入", child.getInputText());
        ArgumentCaptor<String> originRef = ArgumentCaptor.forClass(String.class);
        verify(taskMandateService).issueScopedWithOrigin(eq(child),
                eq(List.of("file_read")), eq("user"), originRef.capture());
        assertTrue(originRef.getValue().startsWith("reassign:run-original:run-new:"));
        assertEquals("abcdef1234567890", originRef.getValue()
                .substring(originRef.getValue().lastIndexOf(':') + 1));
    }

    @Test
    @DisplayName("V-3：旧 run/任务保留（不改写旧子任务状态/字段）")
    void oldRunPreserved() {
        stubParentRow(5000, "executing", null);
        stubReplacedRow("error");
        stubEndedRun(1);

        service.prepare(prepared("fp-preserve"));

        verify(taskMapper, never()).updateById(any(Task.class));
        verify(taskMapper, never()).deleteById(any(Long.class));
    }
}