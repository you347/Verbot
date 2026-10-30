package com.verbot.user.dto.response;

import java.util.List;

/**
 * 用户设置响应，对应 {@code contracts/openapi/java-api.yaml#UserSettings}（文档 3.1）。
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射
 * （如 {@code ttsEnabled} → {@code tts_enabled}、{@code workspacePaths} → {@code workspace_paths}）。</p>
 */
public class UserSettings {

    /** 语音播报开关。 */
    private Boolean ttsEnabled;

    /** 播报音量（0-100）。 */
    private Integer ttsVolume;

    /** 播报场景开关。 */
    private TtsScenes ttsScenes;

    /** 主题（如 dark/light）。 */
    private String theme;

    /** 界面语言（如 zh-CN）。 */
    private String language;

    /** 工作区路径列表。 */
    private List<String> workspacePaths;

    /** 新建任务的默认 token 预算（null = 不限制）。 */
    private Integer defaultTokenBudget;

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

    public TtsScenes getTtsScenes() {
        return ttsScenes;
    }

    public void setTtsScenes(TtsScenes ttsScenes) {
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

    public List<String> getWorkspacePaths() {
        return workspacePaths;
    }

    public void setWorkspacePaths(List<String> workspacePaths) {
        this.workspacePaths = workspacePaths;
    }

    public Integer getDefaultTokenBudget() {
        return defaultTokenBudget;
    }

    public void setDefaultTokenBudget(Integer defaultTokenBudget) {
        this.defaultTokenBudget = defaultTokenBudget;
    }
}