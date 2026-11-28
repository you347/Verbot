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

    public boolean isEnabled() {
        return enabled;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }
}