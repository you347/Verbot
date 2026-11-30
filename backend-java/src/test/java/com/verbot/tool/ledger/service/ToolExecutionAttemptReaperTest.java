package com.verbot.tool.ledger.service;

import com.verbot.tool.ledger.config.ToolLedgerProperties;
import com.verbot.tool.ledger.mapper.ToolExecutionAttemptMapper;

import org.apache.ibatis.annotations.Delete;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.lang.reflect.Method;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * H2-01 attempt TTL 清理单测：批量上限、活跃不删、失败不外抛、保留期钳制。
 *
 * <p>库级语义（真的只有过期终态被删）由
 * {@code ToolExecutionAttemptReaperRealDbTest} 在真实测试库上验证；本类只钉服务层决策，
 * 并用注解反射把「删除谓词」也钉住——避免有人把 {@code running} 写进 WHERE 而单测全绿。</p>
 */
@ExtendWith(MockitoExtension.class)
class ToolExecutionAttemptReaperTest {

    @Mock
    private ToolExecutionAttemptMapper attemptMapper;

    private ToolLedgerProperties properties;

    private ToolExecutionAttemptReaper reaper;

    @BeforeEach
    void setUp() {
        properties = new ToolLedgerProperties();
        // reaper 默认关闭（安全默认）；本类除「关闭」用例外都显式打开
        properties.setAttemptReaperEnabled(true);
        reaper = new ToolExecutionAttemptReaper(attemptMapper, properties);
    }

    @Test
    @DisplayName("安全默认：attempt reaper 默认关闭，避免上线即产生不可逆删除")
    void defaultDisabled() {
        assertFalse(new ToolLedgerProperties().isAttemptReaperEnabled());
    }

    @Test
    @DisplayName("候选超过批量上限：本轮到上限即停，跳过数 = 候选 - 删除")
    void reap_respectsBatchLimit() {
        properties.setAttemptReaperBatchSize(500);
        when(attemptMapper.countExpiredTerminalAttempts(168)).thenReturn(1200L);
        when(attemptMapper.deleteExpiredTerminalAttempts(168, 500)).thenReturn(500);

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertTrue(stats.ok());
        assertEquals(1200L, stats.candidates());
        assertEquals(500, stats.deleted());
        assertEquals(700L, stats.skipped(), "未清完的剩余量必须体现在跳过数上");
        verify(attemptMapper).deleteExpiredTerminalAttempts(168, 500);
    }

    @Test
    @DisplayName("候选未超上限：一次清完，跳过数为 0")
    void reap_clearsAllWhenUnderLimit() {
        when(attemptMapper.countExpiredTerminalAttempts(168)).thenReturn(3L);
        when(attemptMapper.deleteExpiredTerminalAttempts(168, 500)).thenReturn(3);

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertEquals(3, stats.deleted());
        assertEquals(0L, stats.skipped());
    }

    @Test
    @DisplayName("无候选：不执行 DELETE（避免无意义写事务）")
    void reap_noCandidates_skipsDelete() {
        when(attemptMapper.countExpiredTerminalAttempts(168)).thenReturn(0L);

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertTrue(stats.ok());
        assertEquals(0, stats.deleted());
        verify(attemptMapper, never()).deleteExpiredTerminalAttempts(anyInt(), anyInt());
    }

    @Test
    @DisplayName("保留期 0/负值钳制为 1 小时，不允许「立即过期」式全删")
    void reap_clampsRetentionToMinimum() {
        properties.setAttemptRetentionHours(0);
        when(attemptMapper.countExpiredTerminalAttempts(1)).thenReturn(1L);
        when(attemptMapper.deleteExpiredTerminalAttempts(1, 500)).thenReturn(1);

        reaper.reapOnce();

        verify(attemptMapper).countExpiredTerminalAttempts(1);
        verify(attemptMapper).deleteExpiredTerminalAttempts(1, 500);
    }

    @Test
    @DisplayName("批量上限钳制在 [1,5000]")
    void reap_clampsBatchSize() {
        properties.setAttemptReaperBatchSize(0);
        assertEquals(1, properties.getAttemptReaperBatchSize());

        properties.setAttemptReaperBatchSize(99_999);
        assertEquals(5000, properties.getAttemptReaperBatchSize());
    }

    @Test
    @DisplayName("Mapper 异常只记日志：不抛给调用方，ok=false")
    void reap_swallowsMapperFailure() {
        when(attemptMapper.countExpiredTerminalAttempts(anyInt()))
                .thenThrow(new IllegalStateException("db down"));

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertFalse(stats.ok(), "失败必须如实标记，不能假装成功");
        assertEquals(0, stats.deleted());
    }

    @Test
    @DisplayName("清理开关关闭：完全不碰数据库")
    void reap_disabled_doesNothing() {
        properties.setAttemptReaperEnabled(false);

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertTrue(stats.ok());
        assertEquals(0L, stats.candidates());
        verifyNoInteractions(attemptMapper);
    }

    @Test
    @DisplayName("删除谓词契约：只删三类终态 + 已结束 + 过保留期，且不级联主表")
    void deleteSql_contract() throws NoSuchMethodException {
        Method method = ToolExecutionAttemptMapper.class.getMethod(
                "deleteExpiredTerminalAttempts", int.class, int.class);
        Delete annotation = method.getAnnotation(Delete.class);
        assertNotNull(annotation, "删除必须是 @Delete 注解方法");

        String sql = String.join(" ", annotation.value());
        assertTrue(sql.contains("state IN ('succeeded','failed','unknown')"),
                "只允许三类终态进入删除谓词：" + sql);
        assertTrue(sql.contains("finished_at IS NOT NULL"),
                "缺 finished_at 的行不猜、不删：" + sql);
        assertTrue(sql.contains("INTERVAL #{retentionHours} HOUR"),
                "保留期必须参数化，不允许拼死值：" + sql);
        assertTrue(sql.contains("LIMIT #{limit}"), "必须有单轮上限：" + sql);
        assertFalse(sql.contains("'running'"),
                "活跃态绝不能出现在删除谓词里：" + sql);
        assertFalse(sql.contains("FROM tool_executions"),
                "不得级联删除逻辑调用主表：" + sql);
    }
}
