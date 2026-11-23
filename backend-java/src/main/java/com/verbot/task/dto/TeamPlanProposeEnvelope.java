package com.verbot.task.dto;

import com.verbot.task.dto.response.TeamPlanProposeData;

/**
 * Python 内部团队方案响应体外壳（WB-14）：{@code {code, message, data:{team_plan}}}。
 *
 * <p>仅用于读取（Python {@code app.schemas.common.InternalResponse} 同形）。
 * Python 不返回 {@code remaining_budget}，该字段由 Java 计算并回填给前端。</p>
 */
public class TeamPlanProposeEnvelope {

    private int code;

    private String message;

    private TeamPlanProposeData data;

    public int getCode() {
        return code;
    }

    public void setCode(int code) {
        this.code = code;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }

    public TeamPlanProposeData getData() {
        return data;
    }

    public void setData(TeamPlanProposeData data) {
        this.data = data;
    }
}