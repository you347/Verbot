package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.List;
import java.util.Map;

/**
 * clarify 卡/答案落库请求体（WB-3b D7；{@code POST /api/v1/callback/clarify/messages}）。
 *
 * <p><b>边界</b>：Java 只做“把 clarify 卡/答案持久化为 conversation_logs”这件事，
 * 不猜 clarify 语义、不生成卡/答案内容；语义与 emit 时机归 Python（WB-3d）。</p>
 *
 * <p>角色映射（AG-6 §2.3 / D7）：</p>
 * <ul>
 *   <li>{@code kind=card} → assistant 消息，metadata.clarify；</li>
 *   <li>{@code kind=answer} → user 消息，metadata.clarify_resume。</li>
 * </ul>
 *
 * <p>幂等：{@code request_id} 走 {@code callback_dedup}（CHAR(36)，≤36 字符），
 * 重复投递返回首次落库的 {@code message_id}（按 metadata.callback_request_id 回查）。</p>
 */
public class CallbackClarifyMessageRequest {

    /** 任务 ID（必填；归属/会话由 Java 反查 tasks）。 */
    @NotNull(message = "不能为空")
    private Long taskId;

    /** 幂等键（可选，≤36 字符）：建议 Python 用确定性 UUID。 */
    private String requestId;

    /** 消息种类：card=澄清卡（assistant）/ answer=答案（user）。 */
    @NotBlank(message = "不能为空")
    private String kind;

    /** 澄清卡 ID（确定性，与 WS metadata.clarify.cardId 一致）。 */
    @NotBlank(message = "不能为空")
    private String cardId;

    /** 轮次（从 1 开始）。 */
    private Integer round;

    /** 消息正文（卡片摘要文本或用户答案文本）；事件不会复制正文，正文只在本表。 */
    @NotBlank(message = "不能为空")
    private String content;

    /** 决定种类（仅 answer）：answer/skip/other。 */
    private String decisionKind;

    /** resume token 哈希（仅 answer；只存哈希，不存可重放 token）。 */
    private String resumeTokenHash;

    /** 涉及的 slot 键（仅 answer）。 */
    private List<String> slotKeys;

    /** 用户补充的假设说明（仅 answer，可空）。 */
    private String assumptionNote;

    /** 附加元数据（可选）：原样写入 metadata.clarify.extra_metadata / clarify_resume.extra_metadata。 */
    private Map<String, Object> metadata;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getKind() {
        return kind;
    }

    public void setKind(String kind) {
        this.kind = kind;
    }

    public String getCardId() {
        return cardId;
    }

    public void setCardId(String cardId) {
        this.cardId = cardId;
    }

    public Integer getRound() {
        return round;
    }

    public void setRound(Integer round) {
        this.round = round;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getDecisionKind() {
        return decisionKind;
    }

    public void setDecisionKind(String decisionKind) {
        this.decisionKind = decisionKind;
    }

    public String getResumeTokenHash() {
        return resumeTokenHash;
    }

    public void setResumeTokenHash(String resumeTokenHash) {
        this.resumeTokenHash = resumeTokenHash;
    }

    public List<String> getSlotKeys() {
        return slotKeys;
    }

    public void setSlotKeys(List<String> slotKeys) {
        this.slotKeys = slotKeys;
    }

    public String getAssumptionNote() {
        return assumptionNote;
    }

    public void setAssumptionNote(String assumptionNote) {
        this.assumptionNote = assumptionNote;
    }

    public Map<String, Object> getMetadata() {
        return metadata;
    }

    public void setMetadata(Map<String, Object> metadata) {
        this.metadata = metadata;
    }
}