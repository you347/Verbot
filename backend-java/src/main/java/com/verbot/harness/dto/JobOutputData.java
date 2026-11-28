package com.verbot.harness.dto;

/**
 * 公共输出游标响应（{@code GET /api/v1/jobs/{job_id}/output}，R-Batch3A-规划 §3.2）。
 *
 * <p>{@code cursor} 语义为字节偏移；{@code next_cursor} 一定落在 UTF-8 字符边界上
 * （Java 不切断多字节字符）。{@code eof=true} 仅当 Job 终态且已读到文件末尾；
 * {@code total_bytes} 取 spool 文件实际长度；{@code truncated} 取 Job 的截断标志。</p>
 */
public record JobOutputData(
        String jobId,
        String stream,
        String chunk,
        long nextCursor,
        boolean eof,
        boolean truncated,
        long totalBytes) {
}