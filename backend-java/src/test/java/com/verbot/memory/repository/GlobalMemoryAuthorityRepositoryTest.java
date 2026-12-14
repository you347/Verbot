package com.verbot.memory.repository;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 权威回读 SQL 口径（CLC-R1 / R1-A，01 §3.1）。
 *
 * <p>不连真实 MySQL：断言生成的 SQL **显式**包含 approved / 未删 / 未过期条件，
 * 且 user_id 与候选 ID 都作为参数传入（不允许拼接调用方输入）。</p>
 */
@ExtendWith(MockitoExtension.class)
class GlobalMemoryAuthorityRepositoryTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Test
    @DisplayName("可见性 SQL：approved + is_deleted=0 + valid_until 未过期")
    void visibleConditionMatchesContract() {
        assertTrue(GlobalMemoryAuthorityRepository.VISIBLE_CONDITION.contains("review_status = 'approved'"),
                "resolver 必须只返回 approved");
        assertTrue(GlobalMemoryAuthorityRepository.VISIBLE_CONDITION.contains("is_deleted = 0"),
                "resolver 必须排除软删除");
        assertTrue(GlobalMemoryAuthorityRepository.VISIBLE_CONDITION.contains("valid_until IS NULL"),
                "resolver 必须允许长期有效");
        assertTrue(GlobalMemoryAuthorityRepository.VISIBLE_CONDITION.contains("valid_until > NOW()"),
                "resolver 必须排除已过期");
    }

    @Test
    @DisplayName("findVisible：user_id 与 ID 均为参数化，SQL 带 IN 占位符")
    @SuppressWarnings("unchecked")
    void findVisibleUsesParameterizedSql() {
        GlobalMemoryAuthorityRepository repository = new GlobalMemoryAuthorityRepository(jdbcTemplate);
        when(jdbcTemplate.query(anyString(), any(RowMapper.class), any(Object[].class)))
                .thenReturn(List.of());

        repository.findVisible(7L, List.of(101L, 102L));

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate).query(sqlCaptor.capture(), any(RowMapper.class), argsCaptor.capture());

        String sql = sqlCaptor.getValue();
        assertTrue(sql.contains("user_id = ?"), "user_id 必须参数化");
        assertTrue(sql.contains("id IN (?,?)"), "候选 ID 必须参数化：" + sql);
        assertEquals(3, argsCaptor.getValue().length);
        assertEquals(7L, argsCaptor.getValue()[0]);
        assertEquals(101L, argsCaptor.getValue()[1]);
        assertEquals(102L, argsCaptor.getValue()[2]);
    }
}
