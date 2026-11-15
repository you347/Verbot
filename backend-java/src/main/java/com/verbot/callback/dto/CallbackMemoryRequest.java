package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;

/**
 * 回调全局记忆请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/memories}，AI 从对话中提取用户记忆时回调，
 * 由 Java 写入 {@code global_memories} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackMemoryRequest}（文档 11.7 / 第十五节表 24）。</p>
 *
 * <p>注意：{@code user_id} 在 P5/R8 起只作一致性断言，Java 侧以 {@code task_id}/{@code agent_id}
 * 反查 DB 归属作为真源（Backlog B7）；全局记忆无 task 上下文，Python 侧必须透传 {@code agent_id}。</p>
 */
public class CallbackMemoryRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 用户 ID（P5/R8 起仅用于与 DB 归属比对，不作为落库依据）。 */
    private Long userId;

    /** 来源 Agent ID（P5/R8）：Java 按它反查 {@code agents.user_id} 核验归属。 */
    private Long agentId;

    /** 分类：preference/personal_info/habit/special_memory。 */
    @NotBlank(message = "不能为空")
    private String category;

    /** 记忆内容。 */
    @NotBlank(message = "不能为空")
    private String content;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getCategory() {
        return category;
    }

    public void setCategory(String category) {
        this.category = category;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }
}