package com.verbot.harness.dto.internal;

import java.time.LocalDateTime;

/**
 * 心跳响应（{@code InternalJobHeartbeatData}）：返回当前 state 与续约后的租约到期时间。
 * {@code cancel_requested} 也接受心跳（Python 正在 kill）。
 */
public record InternalJobHeartbeatData(
        String state,
        LocalDateTime leaseExpiresAt) {
}