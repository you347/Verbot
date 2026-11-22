package com.verbot.task.dto.request;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Size;

/**
 * 自动拆解请求体，对应 {@code java-api.yaml}
 * {@code POST /api/v1/tasks/{task_id}/decompose}（WB-7A Stage A，additive）。
 *
 * <p>两个字段都可选：{@code max_subtasks} 缺省 3（范围 2..4），
 * {@code instruction} 为补充要求（≤500 字）。服务层再做一次归一化校验，
 * 避免直接调用服务（跳过 Bean Validation）时漏校验。</p>
 */
public class TaskDecomposeRequest {

    @Min(value = 2, message = "max_subtasks 必须在 2..4 之间")
    @Max(value = 4, message = "max_subtasks 必须在 2..4 之间")
    private Integer maxSubtasks;

    @Size(max = 500, message = "instruction 不能超过 500 字")
    private String instruction;

    public Integer getMaxSubtasks() {
        return maxSubtasks;
    }

    public void setMaxSubtasks(Integer maxSubtasks) {
        this.maxSubtasks = maxSubtasks;
    }

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }
}