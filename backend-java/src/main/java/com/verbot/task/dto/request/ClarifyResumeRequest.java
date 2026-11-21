package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotBlank;

import java.util.Map;

/**
 * 澄清卡续跑请求体（{@code POST /api/v1/tasks/{task_id}/clarify}）。
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml#TaskClarifyRequest}（SE-0 契约冻结 / ADR D58，
 * 只增不改）。字段 camelCase，对外由全局 Jackson 映射为 snake_case
 * （{@code resume_token} / {@code slot_patch} / {@code other_text} / {@code skip}）。</p>
 *
 * <p>语义：</p>
 * <ul>
 *   <li>{@code resumeToken} —— 澄清卡 {@code metadata.clarify.resumeToken} 原样回传，**幂等键**
 *       （Redis {@code clarify:resume:{resume_token}} SETNX + TTL 7d，同 token 返回首次结果）；</li>
 *   <li>{@code slotPatch} —— 槽位补丁（slot → 值）；可选；</li>
 *   <li>{@code otherText} —— 「其他补充」自由文本；可选（归一化出 new_intents 时开新轮，不静默丢弃）；</li>
 *   <li>{@code skip} —— 跳过澄清，按卡内 {@code default_if_skipped} 降级并记 assumption_note。</li>
 * </ul>
 */
public class ClarifyResumeRequest {

    /** 澄清卡 resumeToken（幂等键，必填）。 */
    @NotBlank(message = "不能为空")
    private String resumeToken;

    /** 槽位补丁（slot → 值）；可选。 */
    private Map<String, Object> slotPatch;

    /** 「其他补充」自由文本；可选。 */
    private String otherText;

    /** 是否跳过澄清（缺省 false）。 */
    private Boolean skip;

    public String getResumeToken() {
        return resumeToken;
    }

    public void setResumeToken(String resumeToken) {
        this.resumeToken = resumeToken;
    }

    public Map<String, Object> getSlotPatch() {
        return slotPatch;
    }

    public void setSlotPatch(Map<String, Object> slotPatch) {
        this.slotPatch = slotPatch;
    }

    public String getOtherText() {
        return otherText;
    }

    public void setOtherText(String otherText) {
        this.otherText = otherText;
    }

    public Boolean getSkip() {
        return skip;
    }

    public void setSkip(Boolean skip) {
        this.skip = skip;
    }
}