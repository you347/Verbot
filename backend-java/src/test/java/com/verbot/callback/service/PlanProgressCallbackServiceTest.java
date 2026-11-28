package com.verbot.callback.service;

import com.verbot.callback.dto.CallbackTaskPlanProgressRequest;
import com.verbot.callback.dto.CallbackTaskPlanProgressResponse;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.Arrays;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link PlanProgressCallbackService} 单测（R-02J2）。
 *
 * <p>钉住写入契约：仅写 {@code task_plan_steps}；非空 run_id 走
 * {@code INSERT ... ON DUPLICATE KEY UPDATE}；run_id 为空（legacy）走先更新后插入；
 * 幂等重放不新增；非法 status / order / 任务不存在返回 40001；
 * 缺省 description/tool 回退 {@code tasks.plan_steps} 同 order 的值（仍无则空串）。</p>
 */
@ExtendWith(MockitoExtension.class)
class PlanProgressCallbackServiceTest {

    private static final String PLAN_JSON =
            "[{\"order\":1,\"description\":\"计划读取\",\"tool\":\"file_read\"},"
                    + "{\"order\":2,\"description\":\"计划整理\",\"tool\":\"none\"}]";

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private JdbcTemplate jdbcTemplate;

    private PlanProgressCallbackService service;

    @BeforeEach
    void setUp() {
        service = new PlanProgressCallbackService(taskMapper, jdbcTemplate, new ObjectMapper());
    }

    private Task existingTask(String planSteps) {
        Task task = new Task();
        task.setId(50L);
        task.setStatus("executing");
        task.setPlanSteps(planSteps);
        return task;
    }

    private static CallbackTaskPlanProgressRequest.Step step(int order, String description,
                                                             String tool, String status,
                                                             Integer evidenceStepOrder) {
        CallbackTaskPlanProgressRequest.Step step = new CallbackTaskPlanProgressRequest.Step();
        step.setOrder(order);
        step.setDescription(description);
        step.setTool(tool);
        step.setStatus(status);
        step.setEvidenceStepOrder(evidenceStepOrder);
        return step;
    }

    private static CallbackTaskPlanProgressRequest request(String runId,
                                                           CallbackTaskPlanProgressRequest.Step... steps) {
        CallbackTaskPlanProgressRequest request = new CallbackTaskPlanProgressRequest();
        request.setRunId(runId);
        request.setSteps(List.of(steps));
        return request;
    }

    /** 捕获全部 jdbcTemplate.update 的 SQL 与参数（varargs 以 Object[] 捕获）。 */
    private CapturedUpdates captured() {
        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> args = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, atLeastOnce()).update(sql.capture(), args.capture());
        return new CapturedUpdates(sql.getAllValues(), args.getAllValues());
    }

    private record CapturedUpdates(List<String> sqls, List<Object[]> args) {
    }

    @Test
    @DisplayName("非空 run_id：INSERT ... ON DUPLICATE KEY UPDATE 按 (task_id, run_id, order) 写入")
    void upsertWithRunId() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

        CallbackTaskPlanProgressResponse response = service.upsertPlanProgress(50L,
                request("run-1", step(1, "读取", "file_read", "done", 3)));

        assertEquals(50L, response.getTaskId());
        assertEquals("run-1", response.getRunId());
        assertEquals(1, response.getUpserted());

        CapturedUpdates captured = captured();
        assertEquals(1, captured.sqls().size());
        String sql = captured.sqls().get(0);
        assertTrue(sql.startsWith("INSERT INTO task_plan_steps"), sql);
        assertTrue(sql.contains("ON DUPLICATE KEY UPDATE"), sql);
        assertTrue(sql.contains("status = VALUES(status)"), sql);
        Object[] args = captured.args().get(0);
        assertEquals(Arrays.asList(50L, "run-1", 1, "读取", "file_read", "done", 3),
                Arrays.asList(args));
    }

    @Test
    @DisplayName("同一批重放幂等：仍走同一条 upsert SQL，不新增第二种写路径")
    void replaySameBatchIsIdempotent() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);
        CallbackTaskPlanProgressRequest request =
                request("run-1", step(1, "读取", "file_read", "done", 1));

        CallbackTaskPlanProgressResponse first = service.upsertPlanProgress(50L, request);
        CallbackTaskPlanProgressResponse second = service.upsertPlanProgress(50L, request);

        assertEquals(1, first.getUpserted());
        assertEquals(1, second.getUpserted());
        verify(jdbcTemplate, times(2)).update(anyString(), any(Object[].class));
        CapturedUpdates captured = captured();
        assertEquals(2, captured.sqls().stream().filter(s -> s.contains("ON DUPLICATE KEY UPDATE")).count());
    }

    @Test
    @DisplayName("run_id=null（legacy）：先 UPDATE run_id IS NULL，0 行再 INSERT")
    void nullRunIdUpdatesThenInserts() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(0, 1);

        CallbackTaskPlanProgressResponse response = service.upsertPlanProgress(50L,
                request(null, step(2, "整理", "none", "skipped", null)));

        assertNull(response.getRunId());
        assertEquals(1, response.getUpserted());
        CapturedUpdates captured = captured();
        assertEquals(2, captured.sqls().size());
        String updateSql = captured.sqls().get(0);
        assertTrue(updateSql.startsWith("UPDATE task_plan_steps"), updateSql);
        assertTrue(updateSql.contains("run_id IS NULL"), updateSql);
        assertEquals(Arrays.asList("整理", "none", "skipped", null, 50L, 2),
                Arrays.asList(captured.args().get(0)));
        String insertSql = captured.sqls().get(1);
        assertTrue(insertSql.startsWith("INSERT INTO task_plan_steps"), insertSql);
        assertTrue(insertSql.contains("NULL"), insertSql);
        assertEquals(Arrays.asList(50L, 2, "整理", "none", "skipped", null),
                Arrays.asList(captured.args().get(1)));
    }

    @Test
    @DisplayName("run_id=null 重放：UPDATE 命中后不再 INSERT（幂等）")
    void nullRunIdReplayDoesNotInsert() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

        service.upsertPlanProgress(50L, request(" ", step(1, "读取", "file_read", "done", null)));
        service.upsertPlanProgress(50L, request(" ", step(1, "读取", "file_read", "done", null)));

        CapturedUpdates captured = captured();
        assertEquals(2, captured.sqls().size());
        assertTrue(captured.sqls().stream().allMatch(s -> s.startsWith("UPDATE task_plan_steps")));
    }

    @Test
    @DisplayName("非法 status → 40001，且不写库")
    void invalidStatusRejected() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.upsertPlanProgress(
                50L, request("run-1", step(1, "读取", "file_read", "executing", null))));

        assertEquals(40001, ex.getCode());
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("任务不存在 → 40001，且不写库")
    void missingTaskRejected() {
        when(taskMapper.selectById(404L)).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.upsertPlanProgress(
                404L, request("run-1", step(1, "读取", "file_read", "pending", null))));

        assertEquals(40001, ex.getCode());
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("order 非法/重复 → 40001")
    void invalidOrderRejected() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));

        BusinessException zero = assertThrows(BusinessException.class, () -> service.upsertPlanProgress(
                50L, request("run-1", step(0, "读取", "file_read", "done", null))));
        assertEquals(40001, zero.getCode());

        BusinessException duplicate = assertThrows(BusinessException.class, () -> service.upsertPlanProgress(
                50L, request("run-1",
                        step(1, "读取", "file_read", "done", null),
                        step(1, "整理", "none", "done", null))));
        assertEquals(40001, duplicate.getCode());
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("description/tool 缺省：回退 tasks.plan_steps 同 order 的现有值")
    void missingFieldsFallBackToPlanSteps() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(PLAN_JSON));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

        service.upsertPlanProgress(50L,
                request("run-1", step(2, "  ", null, "done", 7)));

        Object[] args = captured().args().get(0);
        assertEquals(Arrays.asList(50L, "run-1", 2, "计划整理", "none", "done", 7),
                Arrays.asList(args));
    }

    @Test
    @DisplayName("无计划可回退：description/tool 落空串，不伪造")
    void missingFieldsWithoutPlanFallBackToEmptyString() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

        service.upsertPlanProgress(50L,
                request("run-1", step(3, null, null, "extra", null)));

        Object[] args = captured().args().get(0);
        assertEquals(Arrays.asList(50L, "run-1", 3, "", "", "extra", null), Arrays.asList(args));
    }

    @Test
    @DisplayName("空 steps：无写操作，upserted=0")
    void emptyStepsIsNoop() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask(null));

        CallbackTaskPlanProgressResponse response =
                service.upsertPlanProgress(50L, request("run-1"));

        assertEquals(0, response.getUpserted());
        assertEquals("run-1", response.getRunId());
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
    }
}