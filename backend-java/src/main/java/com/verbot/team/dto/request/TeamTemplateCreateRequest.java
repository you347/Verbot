package com.verbot.team.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

/**
 * 保存团队模板请求体（WB-19，{@code POST /api/v1/team-templates}）。
 *
 * <p>只携带来源任务与展示字段：<b>不接收客户端 plan</b>；服务端读取该任务
 * {@code work_reports(status='team_plan')} 最新快照并再次校验后写入 {@code plan_json}。</p>
 */
public class TeamTemplateCreateRequest {

    /** 来源父任务 ID（必须属于当前用户且已有已确认的 team_plan 快照）。 */
    @NotNull(message = "不能为空")
    private Long taskId;

    @NotBlank(message = "不能为空")
    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String description;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }
}