package com.verbot.task.dto.request;

/**
 * 更新任务（侧边栏任务管理，2026-10-17；2026-10-28 加 token 预算）。
 *
 * <p>对应 {@code PATCH /api/v1/tasks/{task_id}}，三个字段均为可选，只更新传入的字段：
 * <ul>
 *   <li>{@code title} —— 重命名（1~200 字，去首尾空白后非空）</li>
 *   <li>{@code pinned} —— 置顶 / 取消置顶</li>
 *   <li>{@code tokenBudget} —— token 预算（正整数；预算叫停后调高再重试）</li>
 * </ul>
 * 全为空时直接返回当前任务（幂等无副作用）。
 */
public class TaskUpdateRequest {

    /** 新标题；null 表示不修改 */
    private String title;

    /** 是否置顶；null 表示不修改 */
    private Boolean pinned;

    /**
     * token 预算；null 表示不修改。
     *
     * <p>只在「任务还没下发」（created）或「已经停下」（done/error/cancelled）时允许改：
     * 执行中的任务，预算已随下发请求进了 Python 的图状态，改库不会影响正在跑的这一轮。
     * 改完对下一次 {@code execute} / {@code retry} 生效。</p>
     */
    private Integer tokenBudget;

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }
}
