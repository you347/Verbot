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
import static org.junit.jupiter.api.Assertions.assertTrue;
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
 * <p>重点验证扫描口径（P5/B6）：候选 SQL 只排除终态 {@code done/cancelled/error}，
 * 停在 {@code waiting_input} 等非终态的存量任务仍会被补发。</p>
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
    @DisplayName("waiting_input 存量任务会被补发；扫描 SQL 只排除终态（P5/B6）")
    void run_backfillsWaitingInputTask() {
        // waiting_input 属非终态，必须进入候选；终态由 SQL 的 NOT IN 排除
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
        String scanSql = sqlCaptor.getValue().toLowerCase();
        assertTrue(scanSql.contains("status not in"),
                "扫描 SQL 必须排除终态，避免给 done/cancelled/error 历史任务补发");
        assertTrue(scanSql.contains("done") && scanSql.contains("cancelled") && scanSql.contains("error"));
        assertFalse(scanSql.contains("waiting_input"),
                "非终态（waiting_input 等）不得被排除");
    }
}