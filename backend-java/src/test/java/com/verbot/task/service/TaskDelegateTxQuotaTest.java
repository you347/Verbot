package com.verbot.task.service;

import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

/**
 * WB-13 单测：{@code prepareDelegate} 在持有父任务行锁后**复查**「同一 Agent 活跃子任务」，
 * 关闭「并发 delegate 同时通过服务层预检」的竞态（复用既有 DB 计数，不新增并发器）。
 *
 * <p>数据层用最小 {@link JdbcTemplate} 替身（只实现本路径用到的两个查询），不触 MySQL。</p>
 */
class TaskDelegateTxQuotaTest {

    @Test
    @DisplayName("V-3：事务内复查 agent_busy → DelegateRejectedException 且不插入子任务行")
    void prepareDelegate_rechecksAgentBusyInsideTx() {
        TaskMapper taskMapper = mock(TaskMapper.class);
        JdbcTemplate jdbc = new JdbcTemplate() {
            @Override
            public List<Map<String, Object>> queryForList(String sql, Object... args) {
                Map<String, Object> row = new java.util.HashMap<>();
                row.put("id", 5001L);
                row.put("parent_task_id", null);
                row.put("is_deleted", 0);
                return List.of(row);
            }

            @Override
            public <T> T queryForObject(String sql, Class<T> requiredType, Object... args) {
                // 子任务总数 0；同 Agent 活跃子任务 1 → 必须在事务内拒绝
                long value = sql.contains("agent_id = ?") ? 1L : 0L;
                return requiredType.cast(Long.valueOf(value));
            }
        };
        TaskWriteTxService writeTx = new TaskWriteTxService(
                taskMapper,
                mock(TaskRunService.class),
                mock(TaskMandateService.class),
                mock(TaskDispatchLimiter.class),
                jdbc);

        Task parent = new Task();
        parent.setId(5001L);
        parent.setUserId(7L);
        Task child = new Task();
        child.setId(9001L);
        child.setAgentId(9001L);

        DelegateRejectedException ex = assertThrows(DelegateRejectedException.class,
                () -> writeTx.prepareDelegate(parent, 7L, child, List.of("file_read"), 4));

        assertEquals("agent_busy", ex.getReasonCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }
}