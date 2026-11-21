package com.verbot.task.dto.response;

import java.util.List;

/**
 * 澄清卡续跑响应 data（{@code POST /api/v1/tasks/{task_id}/clarify}）。
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml#TaskClarifyData}（SE-0 契约冻结 / ADR D58）。
 * 字段 camelCase，对外由全局 Jackson 映射为 {@code ok} / {@code card_version} / {@code new_intents}。</p>
 *
 * <p>幂等语义：同 {@code resume_token} 重复提交返回**首次结果**（不重复续跑）。</p>
 */
public class ClarifyResumeData {

    /** 是否受理成功。 */
    private Boolean ok;

    /** 澄清卡版本（本地单调计数，D58 双仓映射；每次被接受的续跑 +1）。 */
    private Integer cardVersion;

    /** {@code otherText} 归一化出的新意图（将开新轮并显式告知）；无则缺省不输出。 */
    private List<String> newIntents;

    public ClarifyResumeData() {
    }

    public ClarifyResumeData(Boolean ok, Integer cardVersion, List<String> newIntents) {
        this.ok = ok;
        this.cardVersion = cardVersion;
        this.newIntents = newIntents;
    }

    public Boolean getOk() {
        return ok;
    }

    public void setOk(Boolean ok) {
        this.ok = ok;
    }

    public Integer getCardVersion() {
        return cardVersion;
    }

    public void setCardVersion(Integer cardVersion) {
        this.cardVersion = cardVersion;
    }

    public List<String> getNewIntents() {
        return newIntents;
    }

    public void setNewIntents(List<String> newIntents) {
        this.newIntents = newIntents;
    }
}