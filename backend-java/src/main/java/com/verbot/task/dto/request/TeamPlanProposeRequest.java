package com.verbot.task.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 团队方案提议请求（WB-14，{@code POST /api/v1/tasks/{task_id}/team-plan}）。
 *
 * <p>{@code instruction} 可选（≤500 字），只作补充要求，不覆盖系统约束；
 * Java 只做归属/顶层/flag/长度校验后转发 Python，<b>不写任何业务表</b>（确认前零副作用）。</p>
 */
public class TeamPlanProposeRequest {

    @Size(max = 500, message = "instruction 不能超过 500 字")
    private String instruction;

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }
}