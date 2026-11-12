package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 回调幂等账本实体，映射表 {@code callback_dedup}（P5/V1）。
 *
 * <p>主键为复合键 {@code (op, request_id)}：插入成功即「首次 claim 成功」，
 * 唯一键冲突（MySQL 1062）即「重复投递」。仅做插入，不做更新/查询判重，
 * 因此实体只声明 {@code op} 为 {@link TableId} 以满足 MyBatis-Plus 的插入约定。</p>
 *
 * <p>依据：{@code database/schema.sql} callback_dedup、{@code database/migrations/2026-11-12_runtime_foundation.sql}。</p>
 */
@TableName("callback_dedup")
public class CallbackDedup {

    /** 回调操作名，与旧 {@code skipIfDuplicate} 的 op 取值保持一致。 */
    @TableId(type = IdType.INPUT)
    private String op;

    /** Python 生成的幂等键（UUID，CHAR(36)）。 */
    private String requestId;

    /** 关联任务 ID，可为空（如记忆/通知等无任务归属的回调）。 */
    private Long taskId;

    /** 写入时间，由数据库默认值 {@code CURRENT_TIMESTAMP} 填充，应用侧不赋值。 */
    private LocalDateTime createdAt;

    public String getOp() {
        return op;
    }

    public void setOp(String op) {
        this.op = op;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
