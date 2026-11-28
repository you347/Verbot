package com.verbot.task.service;

import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-12J {@link TaskMandateService#findStatus(long, long)} 只读复核测试。
 *
 * <p>覆盖：active / revoked / 不存在 / 跨任务 / 非法 ID，以及 scope 只投影
 * {@code workspace_path + allowed_tools}（不泄露其他 JSON 内容）。</p>
 */
@ExtendWith(MockitoExtension.class)
class MandateStatusServiceTest {

    private static final String SCOPE_JSON = "{\"workspace_path\":\"C:\\\\ws\","
            + "\"allowed_tools\":[\"file_read\",\"file_write\"],\"write_outputs\":true}";

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private AgentSkillMapper agentSkillMapper;

    @Mock
    private SkillMapper skillMapper;

    @Mock
    private EventStore eventStore;

    private TaskMandateService service;

    @BeforeEach
    void setUp() {
        service = new TaskMandateService(jdbcTemplate, agentSkillMapper, skillMapper,
                new ObjectMapper(), eventStore);
    }

    private static Map<String, Object> row(LocalDateTime revokedAt) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 501L);
        row.put("scope_json", SCOPE_JSON);
        row.put("policy_version", "pv-r12");
        row.put("revoked_at", revokedAt);
        return row;
    }

    @Test
    @DisplayName("active：revoked_at IS NULL → active=true/revoked=false，scope 只投影两字段")
    void activeMandate() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(row(null)));

        TaskMandateService.MandateStatusView view = service.findStatus(42L, 501L);

        assertTrue(view.active());
        assertFalse(view.revoked());
        assertNull(view.revokedAt());
        assertEquals("pv-r12", view.policyVersion());
        assertEquals("C:\\ws", view.workspacePath());
        assertEquals(List.of("file_read", "file_write"), view.allowedTools());
        verify(jdbcTemplate).queryForList(
                argThat(sql -> sql.contains("FROM task_mandates m")
                        && sql.contains("JOIN tasks t ON t.id = m.task_id")
                        && sql.contains("m.id = ?")
                        && sql.contains("m.task_id = ?")
                        && sql.contains("t.is_deleted = 0")),
                eq(501L), eq(42L));
    }

    @Test
    @DisplayName("revoked：revoked_at 非空 → active=false/revoked=true 且回传 revoked_at")
    void revokedMandate() {
        LocalDateTime revokedAt = LocalDateTime.of(2026, 11, 28, 12, 0, 5);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(row(revokedAt)));

        TaskMandateService.MandateStatusView view = service.findStatus(42L, 501L);

        assertFalse(view.active());
        assertTrue(view.revoked());
        assertEquals(revokedAt, view.revokedAt());
        assertEquals(List.of("file_read", "file_write"), view.allowedTools());
    }

    @Test
    @DisplayName("不存在：查询无行 → 404（40401）")
    void missingMandate() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.findStatus(42L, 501L));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("跨任务：按 (task_id, mandate_id) 组合查询，不匹配即 404（不枚举）")
    void crossTaskMandate() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.findStatus(43L, 501L));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(jdbcTemplate).queryForList(anyString(), eq(501L), eq(43L));
    }

    @Test
    @DisplayName("非法 ID：≤0 直接 404，不查询数据库")
    void invalidIdsRejectedWithoutQuery() {
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class, () -> service.findStatus(0L, 501L)).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class, () -> service.findStatus(42L, -1L)).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("scope_json 损坏/缺字段：安全降级为空工具集、workspace=null（由 Python fail-closed）")
    void malformedScopeFailsSoft() {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 501L);
        row.put("scope_json", "{not-json");
        row.put("policy_version", "pv-r12");
        row.put("revoked_at", null);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));

        TaskMandateService.MandateStatusView view = service.findStatus(42L, 501L);

        assertTrue(view.active());
        assertNull(view.workspacePath());
        assertEquals(List.of(), view.allowedTools());
    }
}