package com.verbot.user.dto.request;

import com.verbot.user.dto.response.TtsScenes;

import java.util.List;

/**
 * 更新用户设置请求体，对应 {@code contracts/openapi/java-api.yaml#UserSettingsUpdateRequest}（文档 3.2）。
 *
 * <p>所有字段可选、部分更新；仅对非 null 字段生效。</p>
 *
 * <p>说明：本请求体<b>不含</b> {@code language}（语言不通过本端点修改）；
 * {@code ttsScenes} 若给出，则按子字段合并进已存储的播报场景配置。</p>
 */
public class UserSettingsUpdateRequest {

    /** 语音播报开关。 */
    private Boolean ttsEnabled;

    /** 播报音量（0-100）。 */
    private Integer ttsVolume;

    /** 播报场景开关（按子字段合并）。 */
    private TtsScenes ttsScenes;

    /** 主题。 */
    private String theme;

    /** 工作区路径列表。 */
    private List<String> workspacePaths;

    /** 新建任务的默认 token 预算（null = 不修改；0 表示清除限制）。 */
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