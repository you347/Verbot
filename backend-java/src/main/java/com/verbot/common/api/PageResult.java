package com.verbot.common.api;

import java.util.List;

/**
 * 统一分页结构。
 *
 * <p>用途：分页接口的 {@code data} 统一为
 * {@code { "records": [], "total": 0, "page": 1, "size": 20 }}（doc/电子规划/p1/P1落地设计.md §九）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 文档 1.4「分页响应」。</p>
 *
 * <p>命名说明：Java 字段 camelCase，Jackson snake_case 输出后与契约字段一致
 * （records / total / page / size）。</p>
 *
 * @param <T> 记录类型
 */
public class PageResult<T> {

    /** 当前页记录列表。 */
    private List<T> records;

    /** 总记录数。 */
    private long total;

    /** 当前页码（从 1 开始）。 */
    private int page;

    /** 每页条数。 */
    private int size;

    public PageResult() {
    }

    public PageResult(List<T> records, long total, int page, int size) {
        this.records = records;
        this.total = total;
        this.page = page;
        this.size = size;
    }

    /** 构造分页结果。 */
    public static <T> PageResult<T> of(List<T> records, long total, int page, int size) {
        return new PageResult<>(records, total, page, size);
    }

    /** 空分页结果（保留当前查询页码与页大小）。 */
    public static <T> PageResult<T> empty(int page, int size) {
        return new PageResult<>(List.of(), 0L, page, size);
    }

    public List<T> getRecords() {
        return records;
    }

    public void setRecords(List<T> records) {
        this.records = records;
    }

    public long getTotal() {
        return total;
    }

    public void setTotal(long total) {
        this.total = total;
    }

    public int getPage() {
        return page;
    }

    public void setPage(int page) {
        this.page = page;
    }

    public int getSize() {
        return size;
    }

    public void setSize(int size) {
        this.size = size;
    }
}