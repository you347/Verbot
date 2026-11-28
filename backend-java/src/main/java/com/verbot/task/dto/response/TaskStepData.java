package com.verbot.task.dto.response;

import com.verbot.task.dto.StepTag;

import java.util.List;

/**
 * 任务步骤，对应 {@code java-api.yaml#TaskStep}（文档 7.8）。
 */
public class TaskStepData {

    private Long id;

    private Integer stepOrder;

    /** 来源运行 ID（{@code task_steps.run_id}；R-07；历史行 null）。 */
    private String runId;

    /** 父步骤 ID（分层/嵌套；NULL 为顶层，P2.7）。 */
    private Long parentStepId;

    private String description;

    /** 步骤类型：search/action/subaction/deadend/running/finish（P2.7）。 */
    private String stepType;

    private String toolUsed;

    /** 步骤标签（文件/来源，用于思考链可视化，P2.7）。 */
    private List<StepTag> tags;

    private String status;

    private Integer durationMs;

    /**
     * 工具输入参数（对应 {@code task_steps.input_params}）。
     *
     * <p>库里是 JSON 列，这里由 {@code TaskServiceImpl#parseInputParams} 反序列化成对象再对外——
     * 不让前端拿到转义过的 JSON 字符串再 parse 一次。前端 L3 工具卡的「参数」区依赖它。</p>
     */
    private Object inputParams;

    /**
     * 工具执行结果（对应 {@code task_steps.output_result}）。
     *
     * <p>成功时为结果摘要，被拒绝/越界/执行失败时为原因文本。前端 L3 工具卡的「结果 / 错误」区依赖它。</p>
     */
    private String outputResult;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Long getParentStepId() {
        return parentStepId;
    }

    public void setParentStepId(Long parentStepId) {
        this.parentStepId = parentStepId;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public String getStepType() {
        return stepType;
    }

    public void setStepType(String stepType) {
        this.stepType = stepType;
    }

    public String getToolUsed() {
        return toolUsed;
    }

    public void setToolUsed(String toolUsed) {
        this.toolUsed = toolUsed;
    }

    public List<StepTag> getTags() {
        return tags;
    }

    public void setTags(List<StepTag> tags) {
        this.tags = tags;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }

    public Object getInputParams() {
        return inputParams;
    }

    public void setInputParams(Object inputParams) {
        this.inputParams = inputParams;
    }

    public String getOutputResult() {
        return outputResult;
    }

    public void setOutputResult(String outputResult) {
        this.outputResult = outputResult;
    }
}