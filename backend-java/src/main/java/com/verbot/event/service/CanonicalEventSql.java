package com.verbot.event.service;

/**
 * canonical 事件读侧共用的 SQL 片段（WB-3c）。
 *
 * <p>API 查询（{@link EventQueryService}）与离线导出（{@link EventExportService}）必须使用
 * 同一过滤与排序口径，否则「导出 JSONL 与 API 对拍」就失去意义：</p>
 * <ul>
 *   <li>{@link #FILTER}：只读 canonical 行（legacy schema_version=0 / 无 seq 不进读侧）；</li>
 *   <li>{@link #ORDER_BY}：稳定顺序 {@code (stream_id, stream_seq, id)}；{@code stream_seq}
 *       在同一 stream 内由 {@code task_event_streams} 分配且唯一，{@code id} 只是防御性
 *       tie-break（uk_task_events_stream_seq 保证同 stream 内不重复）。</li>
 * </ul>
 *
 * <p>注意：本类不负责跨 stream 的全序；{@code stream_id} 参与排序只为让分页游标可推进，
 * 消费方展示时间线应按 {@code occurred_at}，不得把这里的顺序当审计全序（W-D8）。</p>
 */
final class CanonicalEventSql {

    /** canonical 行过滤：legacy 行（schema_version=0 且 stream/seq 为 NULL）不进入读侧。 */
    static final String FILTER = "schema_version >= 1 AND stream_seq IS NOT NULL";

    /** 稳定排序：与 API 分页、JSONL 导出完全一致。 */
    static final String ORDER_BY = "ORDER BY stream_id ASC, stream_seq ASC, id ASC";

    /**
     * 带表别名的稳定排序（WB-7：API 查询 join {@code tasks} 派生父归属后，
     * 未限定的 {@code id} 会与 tasks/p 的同名列歧义，必须限定归属）。
     * 排序语义与 {@link #ORDER_BY} 完全一致，仅加别名前缀。
     *
     * @param alias task_events 在查询中的别名（如 {@code "te"}）
     */
    static String orderBy(String alias) {
        return "ORDER BY " + alias + ".stream_id ASC, " + alias + ".stream_seq ASC, "
                + alias + ".id ASC";
    }

    private CanonicalEventSql() {
    }
}