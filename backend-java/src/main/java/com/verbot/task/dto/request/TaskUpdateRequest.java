package com.verbot.task.dto.request;

/**
 * 更新任务（侧边栏任务管理，2026-10-17）。
 *
 * <p>对应 {@code PATCH /api/v1/tasks/{task_id}}，两个字段均为可选，只更新传入的字段：
 * <ul>
 *   <li>{@code title} —— 重命名（1~200 字，去首尾空白后非空）</li>
 *   <li>{@code pinned} —— 置顶 / 取消置顶</li>
 * </ul>
 * 两者都为空时直接返回当前任务（幂等无副作用）。
 */
public class TaskUpdateRequest {

    /** 新标题；null 表示不修改 */
    private String title;

    /** 是否置顶；null 表示不修改 */
    private Boolean pinned;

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
}
