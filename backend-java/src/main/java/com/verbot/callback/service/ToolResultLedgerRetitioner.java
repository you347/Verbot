package com.verbot.callback.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;

/**
 * 工具结果账本保留期清理（P6/A1）。
 *
 * <p>为什么必须有：{@code tool_result_events.content} 是 MEDIUMTEXT，每次工具调用追加大段正文。
 * 只追加不删会让库无上限长——P6/A1 用「入账换可回溯」，reaper 用「保留期换可控体积」。</p>
 *
 * <p>语义：</p>
 * <ul>
 *   <li>{@code verbot.tool-ledger.retention-days} 为账本保留天数，{@code <=0} 表示关闭清理
 *       （表只增不减，运维自行外部归档）；</li>
 *   <li>按 {@code created_at < now - retention} 分批 {@code DELETE ... LIMIT batch-size}，
 *       走 {@code idx_tool_result_events_created}，避免一条大事务锁住整段历史；</li>
 *   <li>一轮最多 {@code max-batches-per-run} 批，剩下的留给下一轮——清理是后台兜底，不追求追平；</li>
 *   <li>只删不改：账本没有 UPDATE 路径，删除是唯一让一行消失的方式（对齐 CLC 的派生数据级联擦除）。</li>
 * </ul>
 *
 * <p>事务：本类不加 {@code @Transactional}，每批 DELETE 各自自动提交，不做跨批长事务。</p>
 *
 * <p>异常：表不存在/查询失败只 WARN 并结束本轮，不让定时任务抛未捕获异常。</p>
 */
@Component
public class ToolResultLedgerRetitioner {

    private static final Logger log = LoggerFactory.getLogger(ToolResultLedgerRetitioner.class);

    private final JdbcTemplate jdbcTemplate;

    /** 保留天数；{@code <=0} 关闭清理。 */
    @Value("${verbot.tool-ledger.retention-days:30}")
    private int retentionDays;

    /** 单批删除行数上限。 */
    @Value("${verbot.tool-ledger.reap-batch-size:1000}")
    private int batchSize;

    /** 单轮最多批数（限制一轮的体积削减量，防止极端积压时长时间占用连接）。 */
    @Value("${verbot.tool-ledger.reap-max-batches-per-run:20}")
    private int maxBatchesPerRun;

    public ToolResultLedgerRetitioner(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 定时入口：本类所有 @Scheduled 方法保持 void（与仓库既有扫描器一致），计数交给 {@link #reapOnce()}。 */
    @Scheduled(fixedDelayString = "${verbot.tool-ledger.reap-interval-ms:600000}",
            initialDelayString = "${verbot.tool-ledger.reap-initial-delay-ms:60000}")
    public void reap() {
        reapOnce();
    }

    /**
     * 执行一轮清理（包内可见，供单测与 realDb 用例直接断言删除行数）。
     *
     * @return 本轮删除的行数；{@code retention-days <= 0} 时恒为 0
     */
    int reapOnce() {
        if (retentionDays <= 0) {
            return 0;
        }
        LocalDateTime cutoff = LocalDateTime.now().minusDays(retentionDays);
        int limit = batchSize > 0 ? batchSize : 1000;
        int rounds = maxBatchesPerRun > 0 ? maxBatchesPerRun : 1;
        int deleted = 0;
        for (int i = 0; i < rounds; i++) {
            int affected;
            try {
                affected = jdbcTemplate.update(
                        "DELETE FROM tool_result_events WHERE created_at < ? LIMIT ?", cutoff, limit);
            } catch (RuntimeException ex) {
                log.warn("工具结果账本清理失败（保留原样，下一轮重试）：cutoff={}", cutoff, ex);
                return deleted;
            }
            deleted += affected;
            if (affected < limit) {
                break;
            }
        }
        if (deleted > 0) {
            log.info("工具结果账本清理完成: 删除 {} 行（早于 {}，保留 {} 天）", deleted, cutoff, retentionDays);
        }
        return deleted;
    }
}
