package com.verbot.callback.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.Assertions;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.QueryTimeoutException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.test.util.ReflectionTestUtils;

import java.lang.reflect.Method;
import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P6/A1 账本保留期清理单测（纯 Mockito）。
 *
 * <p>{@code tool_result_events.content} 是 MEDIUMTEXT，只追加不删等于把账本变成黑洞——
 * A1 用「入账」换「可回溯」，就必须有人用「保留期」换「体积可控」。本文件钉住清理器的四条语义：</p>
 * <ul>
 *   <li>{@code retention-days <= 0} → 完全关闭，一条 SQL 都不发（运维自选外部归档）；</li>
 *   <li>分批删除：单批 {@code LIMIT batch-size}，够一批才继续，避免一条大事务锁住整段历史；</li>
 *   <li>单轮最多 {@code max-batches-per-run} 批，追不平就留给下一轮（后台兜底，不追求实时）；</li>
 *   <li>失败只 WARN 并返回已删条数，绝不让 {@code @Scheduled} 抛未捕获异常拖垮调度线程；
 *       {@code @Scheduled} 方法本身保持 {@code void}（仓库既有约定，Spring 也强制校验）。</li>
 * </ul>
 *
 * <p>matcher 写法注意：本文件一律用 {@code any(String.class)} + {@code any(Object.class)} 逐位匹配
 * {@code JdbcTemplate.update(String, Object...)}。裸 {@code any()} 在 Mockito 5.7+ 的变长参数位上匹配
 * 【整个变长数组】而非单个元素，写成 {@code update(anyString(), any(), any())} 会静默匹配不上——
 * 桩不生效、verify 报「wanted but not invoked」，看起来倒像是业务缺陷。（已用探针实测确认）</p>
 */
@ExtendWith(MockitoExtension.class)
class ToolResultLedgerRetitionerTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    private ToolResultLedgerRetitioner newRetitioner(int retentionDays, int batchSize, int maxBatches) {
        ToolResultLedgerRetitioner retitioner = new ToolResultLedgerRetitioner(jdbcTemplate);
        ReflectionTestUtils.setField(retitioner, "retentionDays", retentionDays);
        ReflectionTestUtils.setField(retitioner, "batchSize", batchSize);
        ReflectionTestUtils.setField(retitioner, "maxBatchesPerRun", maxBatches);
        return retitioner;
    }

    @Test
    @DisplayName("关闭开关：retention-days<=0 → 一轮删 0 行，且不发任何 SQL")
    void reap_retentionNonPositive_doesNothing() {
        assertEquals(0, newRetitioner(0, 1000, 20).reapOnce());
        assertEquals(0, newRetitioner(-1, 1000, 20).reapOnce());

        verify(jdbcTemplate, never()).update(any(String.class), any(Object.class), any(Object.class));
    }

    @Test
    @DisplayName("删除条件：created_at < now - retention，单批带 LIMIT")
    void reap_usesCutoffOnCreatedAt() {
        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(0);
        LocalDateTime expected = LocalDateTime.now().minusDays(30);

        newRetitioner(30, 1000, 20).reapOnce();

        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object> cutoffArg = ArgumentCaptor.forClass(Object.class);
        ArgumentCaptor<Object> limitArg = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(sql.capture(), cutoffArg.capture(), limitArg.capture());
        String statement = sql.getValue();
        assertTrue(statement.startsWith("DELETE FROM tool_result_events"), statement);
        assertTrue(statement.contains("created_at < ?"), statement);
        assertTrue(statement.contains("LIMIT ?"), statement);
        LocalDateTime cutoff = (LocalDateTime) cutoffArg.getValue();
        // 允许秒级误差：cutoff 必须≈now-30d，不能是 now 或 now-31d
        assertTrue(!cutoff.isAfter(expected.plusMinutes(5)) && !cutoff.isBefore(expected.minusMinutes(5)),
                "cutoff 应≈now-30d，实际=" + cutoff);
        assertEquals(1000, ((Number) limitArg.getValue()).intValue());
    }

    @Test
    @DisplayName("分批：够一批继续下一批，不满即停（不多跑一轮空转）")
    void reap_loopsWhileBatchIsFull() {
        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(1000, 1000, 40);

        int deleted = newRetitioner(30, 1000, 20).reapOnce();

        assertEquals(2040, deleted);
        verify(jdbcTemplate, times(3)).update(any(String.class), any(Object.class), any(Object.class));
    }

    @Test
    @DisplayName("单轮限量：批数到了上限就收手，剩下的留给下一轮")
    void reap_stopsAtMaxBatchesPerRun() {
        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(10);

        int deleted = newRetitioner(30, 10, 2).reapOnce();

        assertEquals(20, deleted);
        verify(jdbcTemplate, times(2)).update(any(String.class), any(Object.class), any(Object.class));
    }

    @Test
    @DisplayName("异常配置兜底：batch-size/批数非正数时按 1000/1 执行")
    void reap_nonPositiveTuning_fallsBackToSafeDefaults() {
        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(0);

        assertEquals(0, newRetitioner(30, 0, 0).reapOnce());

        ArgumentCaptor<Object> limitArg = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(any(String.class), any(Object.class), limitArg.capture());
        assertEquals(1000, ((Number) limitArg.getValue()).intValue());
    }

    @Test
    @DisplayName("DB 异常：WARN 后返回已删条数，不把异常抛给调度线程")
    void reap_dbError_returnsPartialCountAndDoesNotThrow() {
        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(5)
                .thenThrow(new QueryTimeoutException("lock wait timeout"));

        // 首批必须删满（affected == batch-size）才会进第二批；第二批炸，才谈得上「中断处收口」
        int deleted = newRetitioner(30, 5, 20).reapOnce();

        assertEquals(5, deleted);
        verify(jdbcTemplate, times(2)).update(any(String.class), any(Object.class), any(Object.class));
    }

    @Test
    @DisplayName("定时入口保持 void（仓库 @Scheduled 约定）且只转发一轮清理")
    void reap_scheduledEntryIsVoidAndRunsOnce() throws NoSuchMethodException {
        Method entry;
        try {
            entry = ToolResultLedgerRetitioner.class.getDeclaredMethod("reap");
        } catch (NoSuchMethodException e) {
            throw new AssertionError(
                    "ToolResultLedgerRetitioner 的 @Scheduled 入口 reap() 被改名或删除", e);
        }
        assertEquals(void.class, entry.getReturnType(), "@Scheduled 方法必须返回 void");
        assertNotNull(entry.getAnnotation(Scheduled.class), "reap() 必须保留 @Scheduled 注解");

        when(jdbcTemplate.update(any(String.class), any(Object.class), any(Object.class))).thenReturn(0);
        newRetitioner(7, 500, 3).reap();

        verify(jdbcTemplate, times(1)).update(any(String.class), any(Object.class), any(Object.class));
    }
}
