package com.verbot.tool.ledger.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * 工具执行账本配置（C3-J）。
 *
 * <p>前缀 {@code verbot.tool-exec-ledger}，与 P6/A1 的 {@code verbot.tool-ledger}
 * （工具<b>结果</b>原文归档，tool_result_events）不是同一个账本，刻意分开命名。
 * 环境变量 {@code TOOL_EXEC_LEDGER_ENABLED} 与 Python 侧
 * {@code tool_exec_ledger_enabled}（C3-P）同名同义。</p>
 *
 * <p>开关默认 <b>false</b>：关闭时 5 个内部端点统一 503 {@code TOOL_LEDGER_DISABLED}
 * （Python 客户端 fail-soft，不阻断工具主链路）。回滚只需置 false，新表与已落数据保留。</p>
 */
@Component
@ConfigurationProperties(prefix = "verbot.tool-exec-ledger")
public class ToolLedgerProperties {

    private boolean enabled = false;

    /**
     * H2-01：attempt TTL 清理开关（默认<b>关</b>）。
     *
     * <p>reaper 是唯一会<b>不可逆删除</b>数据的默认行为，因此与其它危险开关一致默认关闭；
     * 打开后只删「终态 + 已结束 + 超过保留期」的过程行，主表 {@code tool_executions}
     * 一行不动。保留期默认 168 小时（7 天），足以覆盖排障窗口。</p>
     */
    private boolean attemptReaperEnabled = false;

    /** 终态 attempt 保留小时数（&lt;1 按 1 处理，避免「立即过期」误删）。默认 168（7 天）。 */
    private int attemptRetentionHours = 168;

    /** 单轮删除上限（默认 500；上限 5000），避免一次长事务。 */
    private int attemptReaperBatchSize = 500;

    public boolean isEnabled() {
        return enabled;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public boolean isAttemptReaperEnabled() {
        return attemptReaperEnabled;
    }

    public void setAttemptReaperEnabled(boolean attemptReaperEnabled) {
        this.attemptReaperEnabled = attemptReaperEnabled;
    }

    /** 保留期下限钳制：0/负数会让所有终态 attempt 立刻可删，按 1 小时处理。 */
    public int getAttemptRetentionHours() {
        return Math.max(1, attemptRetentionHours);
    }

    public void setAttemptRetentionHours(int attemptRetentionHours) {
        this.attemptRetentionHours = attemptRetentionHours;
    }

    /** 批量上限钳制在 [1, 5000]：过小会让积压清不动，过大则单事务过长。 */
    public int getAttemptReaperBatchSize() {
        return Math.max(1, Math.min(5000, attemptReaperBatchSize));
    }

    public void setAttemptReaperBatchSize(int attemptReaperBatchSize) {
        this.attemptReaperBatchSize = attemptReaperBatchSize;
    }
}