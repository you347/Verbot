package com.verbot.project.dto.request;

import com.verbot.project.dto.ProjectFolder;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 更新项目请求体，对应 {@code java-api.yaml#ProjectUpdateRequest}。
 *
 * <p>支持改名 / 置顶 / 归档 / 文件夹集合（LA-13）；至少传一个字段；
 * 未归档系统项目不可修改。文件夹集合变化时必须提供 {@code apply_to}。</p>
 */
public class ProjectUpdateRequest {

    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    private Boolean pinned;

    private Boolean archived;

    /** LA-13：关联文件夹集合 [{path, primary}]；变化时必填 apply_to。 */
    @Size(max = 20)
    @Valid
    private List<ProjectFolder> folders;

    /** LA-13：new_sessions_only（默认）| active_sessions。 */
    @Pattern(regexp = "new_sessions_only|active_sessions", message = "apply_to 只能是 new_sessions_only/active_sessions")
    private String applyTo;

    public List<ProjectFolder> getFolders() {
        return folders;
    }

    public void setFolders(List<ProjectFolder> folders) {
        this.folders = folders;
    }

    public String getApplyTo() {
        return applyTo;
    }

    public void setApplyTo(String applyTo) {
        this.applyTo = applyTo;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    public Boolean getArchived() {
        return archived;
    }

    public void setArchived(Boolean archived) {
        this.archived = archived;
    }
}
