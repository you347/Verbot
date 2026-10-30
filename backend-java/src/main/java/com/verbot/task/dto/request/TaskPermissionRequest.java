package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;

/**
 * 操作许可回执请求体（{@code POST /api/v1/tasks/{task_id}/permission}）。
 *
 * <p>用户对高风险工具（shell_exec / code_exec）的执行决定。三档语义：</p>
 * <ul>
 *   <li>{@code allow_once} —— 只允许这一次；</li>
 *   <li>{@code allow_task} —— 本任务内同类工具不再询问；</li>
 *   <li>{@code deny} —— 拒绝，工具不执行。</li>
 * </ul>
 */
public class TaskPermissionRequest {

    @NotBlank(message = "不能为空")
    private String requestId;

    @NotBlank(message = "不能为空")
    @Pattern(regexp = "allow_once|allow_task|deny", message = "只能是 allow_once / allow_task / deny")
    private String decision;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getDecision() {
        return decision;
    }

    public void setDecision(String decision) {
        this.decision = decision;
    }
}
