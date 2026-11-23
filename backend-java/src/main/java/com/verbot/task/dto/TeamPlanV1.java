package com.verbot.task.dto;

import java.util.List;

/**
 * 团队方案 JSON（WB-14 Stage C1，版本 {@code team_plan_v1}）。
 *
 * <p>形状在 WB-14 卡 §2 冻结：{@code {version, brief, members[]}}；成员字段见
 * {@link TeamPlanMember}。本对象只做传输/校验/快照，不新增数据库表/列（C-D11）。</p>
 *
 * <p>生命周期：提议端返回草案 → 前端预览/编辑 → 确认端携带同一 JSON；
 * 确认成功后原样写入父任务 {@code work_reports} 的结论文本（快照，供刷新/审计），
 * 依赖图只能从该快照重建（R8：不落 DB 列）。</p>
 */
public class TeamPlanV1 {

    /** 固定 {@code team_plan_v1}（缺失/不匹配即拒绝）。 */
    private String version;

    /** 团队目标/接口约定/产物引用（≤1000 字；可空）。 */
    private String brief;

    private List<TeamPlanMember> members;

    public String getVersion() {
        return version;
    }

    public void setVersion(String version) {
        this.version = version;
    }

    public String getBrief() {
        return brief;
    }

    public void setBrief(String brief) {
        this.brief = brief;
    }

    public List<TeamPlanMember> getMembers() {
        return members;
    }

    public void setMembers(List<TeamPlanMember> members) {
        this.members = members;
    }
}