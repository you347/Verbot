package com.verbot.memory.dto.request;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 共享记忆权威回读请求体（CLC-R1 / R1-A，01 §3.1）。
 *
 * <p>只读；不携带正文或 acl 等内部字段。{@code memory_ids} 1～32 个，
 * 服务端去重后升序处理。</p>
 *
 * <p>字段 camelCase，由全局 Jackson snake_case 策略映射为 {@code user_id} / {@code memory_ids}。</p>
 */
public class CallbackGlobalMemoryResolveRequest {

    @NotNull
    @Positive
    private Long userId;

    @NotEmpty
    @Size(max = 32)
    @Valid
    private List<@NotNull @Positive Long> memoryIds;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public List<Long> getMemoryIds() {
        return memoryIds;
    }

    public void setMemoryIds(List<Long> memoryIds) {
        this.memoryIds = memoryIds;
    }
}
