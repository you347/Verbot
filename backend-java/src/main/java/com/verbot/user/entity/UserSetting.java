package com.verbot.user.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 用户设置实体，映射表 {@code user_settings}（与 {@code users} 一对一）。
 *
 * <p>依据契约：{@code database/schema.sql} user_settings 表定义、
 * {@code contracts/openapi/java-api.yaml} 第三节（tag: user）。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 *
 * <p>JSON 说明：{@code ttsScenes} / {@code workspacePaths} 对应 JSON 列，实体里以原始
 * JSON 字符串承载，序列化/反序列化由 Service 层用 Jackson 完成。</p>
 */
@TableName("user_settings")
public class UserSetting {

    /** 设置 ID，主键（BIGINT UNSIGNED AUTO_INCREMENT）。 */
    @TableId(type = IdType.AUTO)
    private Long id;

    /** 所属用户 ID（一对一唯一，外键 → users.id）。 */
    private Long userId;

    /** 语音播报开关：1=开启 0=关闭。 */
    private Boolean ttsEnabled;

    /** 播报音量（0-100）。 */
    private Integer ttsVolume;

    /** 播报场景配置，原始 JSON 字符串。 */
    private String ttsScenes;

    /** 主题：dark/light。 */
    private String theme;

    /** 界面语言（如 zh-CN）。 */
    private String language;

    /** 新建任务的默认 token 预算（null = 不限制）。 */
    private Integer defaultTokenBudget;

    /** 工作区路径白名单，原始 JSON 数组字符串。 */
    private String workspacePaths;

    /** 创建时间（DB 默认值写入）。 */
    private LocalDateTime createdAt;

    /** 更新时间（DB 默认值写入）。 */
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

    public Boolean getTtsEnabled() {
        return ttsEnabled;
    }

    public void setTtsEnabled(Boolean ttsEnabled) {
        this.ttsEnabled = ttsEnabled;
    }

    public Integer getTtsVolume() {
        return ttsVolume;
    }

    public void setTtsVolume(Integer ttsVolume) {
        this.ttsVolume = ttsVolume;
    }

    public String getTtsScenes() {
        return ttsScenes;
    }

    public void setTtsScenes(String ttsScenes) {
        this.ttsScenes = ttsScenes;
    }

    public String getTheme() {
        return theme;
    }

    public void setTheme(String theme) {
        this.theme = theme;
    }

    public String getLanguage() {
        return language;
    }

    public void setLanguage(String language) {
        this.language = language;
    }

    public Integer getDefaultTokenBudget() {
        return defaultTokenBudget;
    }

    public void setDefaultTokenBudget(Integer defaultTokenBudget) {
        this.defaultTokenBudget = defaultTokenBudget;
    }

    public String getWorkspacePaths() {
        return workspacePaths;
    }

    public void setWorkspacePaths(String workspacePaths) {
        this.workspacePaths = workspacePaths;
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