package com.verbot.autonomy.scheduler.mapper;

import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.time.LocalDateTime;

/**
 * 调度器专用数据访问（K-S）。
 *
 * <p>只补 K-J2 inbox service 未暴露的只读用量统计与“DEFER 释放租约并保留 pending”的
 * 条件更新；claim/ack/提案写入全部复用 {@code AutonomyInboxService}，不复制其语义。</p>
 *
 * <ul>
 *   <li>{@link #countDoneSince}：频率/预算的已处理计数（排除 proposal，只统计调度器
 *       实际处理完的事件）；</li>
 *   <li>{@link #countInFlight}：并发预算的 processing 计数（排除当前事件）；</li>
 *   <li>{@link #releaseForDefer}：把持租约的 processing 行退回 pending 并设置新的
 *       available_at；条件含 status/claimed_by/lease_until，天然幂等且不会误伤他人租约。</li>
 * </ul>
 */
public interface AutonomySchedulerMapper {

    /** 自 {@code since} 起该用户已 done 的非 proposal 事件数。 */
    @Select("SELECT COUNT(*) FROM agent_inbox WHERE user_id = #{userId}"
            + " AND status = 'done' AND event_type <> 'proposal'"
            + " AND processed_at >= #{since}")
    long countDoneSince(@Param("userId") long userId, @Param("since") LocalDateTime since);

    /** 该用户当前 processing 的事件数（排除本轮正在处理的事件）。 */
    @Select("SELECT COUNT(*) FROM agent_inbox WHERE user_id = #{userId}"
            + " AND status = 'processing' AND id <> #{excludeId}")
    long countInFlight(@Param("userId") long userId, @Param("excludeId") long excludeId);

    /**
     * DEFER：保留 pending，仅推进 available_at 并清空租约。
     *
     * @return 1=成功退回 pending；0=租约已丢失/行已变化（调用方按 skipped 处理）
     */
    @Update("UPDATE agent_inbox SET status = 'pending', available_at = #{availableAt},"
            + " claimed_by = NULL, lease_until = NULL, last_error = #{note}"
            + " WHERE id = #{id} AND status = 'processing'"
            + " AND claimed_by = #{claimedBy} AND lease_until > #{now}")
    int releaseForDefer(@Param("id") long id,
                        @Param("claimedBy") String claimedBy,
                        @Param("availableAt") LocalDateTime availableAt,
                        @Param("note") String note,
                        @Param("now") LocalDateTime now);
}