package com.verbot.task.dto.request;

/**
 * 内部既有 run 执行请求（WB-15，可选请求体）。
 *
 * <p>Python 团队 runner 触发/轮询成员 run 时下发：</p>
 * <ul>
 *   <li>{@code permissionMode}：成员计划权限模式（与父全局取 min，只收紧）；</li>
 *   <li>{@code approvalTaskId}：审批面板/回执归属任务（团队成员=父任务 id）。</li>
 * </ul>
 *
 * <p>两种字段均可缺省（旧调用无请求体时行为不变）；JSON 字段名由全局 snake_case
 * 配置映射为 {@code permission_mode / approval_task_id}。</p>
 */
public class InternalRunExecuteRequest {

    private String permissionMode;

    private Long approvalTaskId;

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }

    public Long getApprovalTaskId() {
        return approvalTaskId;
    }

    public void setApprovalTaskId(Long approvalTaskId) {
        this.approvalTaskId = approvalTaskId;
    }
}