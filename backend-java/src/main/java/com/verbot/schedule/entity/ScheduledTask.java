package com.verbot.schedule.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 定时任务（任务模板 + 调度规则），映射表 {@code scheduled_tasks}。
 *
 * <p>只存"什么时候、用什么提示词、在哪个工作区跑"，不存执行结果——
 * 每次运行都会生成一条真实 {@code tasks} 记录，历史与简报都在那边。</p>
 */
@TableName("scheduled_tasks")
public class ScheduledTask {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String name;

    private Long agentId;

    private String inputText;

    private String commandMode;

    private String workspacePath;

    private Integer tokenBudget;

    /** daily / weekly / interval */
    private String scheduleKind;

    private Integer scheduleHour;

    private Integer scheduleMinute;

    /** weekly：1=周一 … 7=周日 */
    private Integer scheduleWeekday;

    private Integer intervalMinutes;

    private Boolean enabled;

    private LocalDateTime nextRunAt;

    private LocalDateTime lastRunAt;

    private Long lastTaskId;

    private Integer runCount;

    /** 最近一次派发结果：succeeded / failed；NULL=从未派发（WB-4）。 */
    private String lastStatus;

    /** 最近一次派发失败原因（截断≤500 字符）；成功时为 NULL（WB-4）。 */
    private String lastError;

    /** 最近一次派发尝试时间；NULL=从未派发（WB-4）。 */
    private LocalDateTime lastAttemptAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public String getScheduleKind() {
        return scheduleKind;
    }

    public void setScheduleKind(String scheduleKind) {
        this.scheduleKind = scheduleKind;
    }

    public Integer getScheduleHour() {
        return scheduleHour;
    }

    public void setScheduleHour(Integer scheduleHour) {
        this.scheduleHour = scheduleHour;
    }

    public Integer getScheduleMinute() {
        return scheduleMinute;
    }

    public void setScheduleMinute(Integer scheduleMinute) {
        this.scheduleMinute = scheduleMinute;
    }

    public Integer getScheduleWeekday() {
        return scheduleWeekday;
    }

    public void setScheduleWeekday(Integer scheduleWeekday) {
        this.scheduleWeekday = scheduleWeekday;
    }

    public Integer getIntervalMinutes() {
        return intervalMinutes;
    }

    public void setIntervalMinutes(Integer intervalMinutes) {
        this.intervalMinutes = intervalMinutes;
    }

    public Boolean getEnabled() {
        return enabled;
    }

    public void setEnabled(Boolean enabled) {
        this.enabled = enabled;
    }

    public LocalDateTime getNextRunAt() {
        return nextRunAt;
    }

    public void setNextRunAt(LocalDateTime nextRunAt) {
        this.nextRunAt = nextRunAt;
    }

    public LocalDateTime getLastRunAt() {
        return lastRunAt;
    }

    public void setLastRunAt(LocalDateTime lastRunAt) {
        this.lastRunAt = lastRunAt;
    }

    public Long getLastTaskId() {
        return lastTaskId;
    }

    public void setLastTaskId(Long lastTaskId) {
        this.lastTaskId = lastTaskId;
    }

    public Integer getRunCount() {
        return runCount;
    }

    public void setRunCount(Integer runCount) {
        this.runCount = runCount;
    }

    public String getLastStatus() {
        return lastStatus;
    }

    public void setLastStatus(String lastStatus) {
        this.lastStatus = lastStatus;
    }

    public String getLastError() {
        return lastError;
    }

    public void setLastError(String lastError) {
        this.lastError = lastError;
    }

    public LocalDateTime getLastAttemptAt() {
        return lastAttemptAt;
    }

    public void setLastAttemptAt(LocalDateTime lastAttemptAt) {
        this.lastAttemptAt = lastAttemptAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}
