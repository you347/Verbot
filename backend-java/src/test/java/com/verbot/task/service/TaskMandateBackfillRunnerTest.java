package com.verbot.task.service;

import com.verbot.task.entity.Task;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.boot.ApplicationArguments;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link TaskMandateBackfillRunner} 单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>重点验证扫描口径：Runner 的候选 SQL <b>不按 status 过滤</b>，
 * 因此停在 {@code waiting_input} 的存量任务同样会被补发授权。本卡不改 Runner 业务逻辑，
 * 测试只锁定其现有行为。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskMandateBackfillRunnerTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private TaskMandateService taskMandateService;

    private TaskMandateBackfillRunner runner;

    @BeforeEach
    void setUp() {
        runner = new TaskMandateBackfillRunner(taskMandateService, jdbcTemplate);
    }

    @Test
    @DisplayName("waiting_input 存量任务（mandate_id 为空）会被补发：扫描 SQL 无 status 过滤")
    void run_backfillsWaitingInputTask() {
        // 该任务在库里状态是 waiting_input，但 Runner 只按 mandate_id/is_deleted 扫描
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 42L);
        row.put("user_id", 1L);
        row.put("agent_id", 5L);
        row.put("input_type", "text");
        row.put("workspace_path", "/tmp/ws");
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class))).thenReturn(List.of(42L));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any())).thenReturn(List.of("file_read"));
        when(taskMandateService.ensureIssued(any(Task.class), anyList())).thenReturn(
                new TaskMandateService.Mandate(700L, Map.of(), "pv", null));

        runner.run(mock(ApplicationArguments.class));

        ArgumentCaptor<Task> taskCaptor = ArgumentCaptor.forClass(Task.class);
        verify(taskMandateService).ensureIssued(taskCaptor.capture(), eq(List.of("file_read")));
        assertEquals(42L, taskCaptor.getValue().getId());

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).queryForList(sqlCaptor.capture(), eq(Long.class));
        assertFalse(sqlCaptor.getValue().toLowerCase().contains("status"),
                "扫描 SQL 不应按 status 过滤，waiting_input 任务也必须进入补发候选");
    }
}