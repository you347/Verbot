package com.verbot.task.dto.response;

/**
 * 无快照时的降级证据：{@code task_steps} 写工具记录，对应 {@code java-api.yaml#TouchedFile}。
 *
 * <p>只有触碰事实（路径/工具/步骤），没有内容 Diff；{@code status} 保留步骤原文，
 * 不归并、不伪造。</p>
 */
public class TouchedFileData {

    /** 相对工作区、POSIX 风格路径。 */
    private String path;

    /** file_write / file_edit / apply_patch。 */
    private String tool;

    private Integer stepOrder;

    /** task_steps.status 原文。 */
    private String status;

    /** 固定为 {@code step}（证据来源）。 */
    private String evidence;

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }

    public String getTool() {
        return tool;
    }

    public void setTool(String tool) {
        this.tool = tool;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getEvidence() {
        return evidence;
    }

    public void setEvidence(String evidence) {
        this.evidence = evidence;
    }
}