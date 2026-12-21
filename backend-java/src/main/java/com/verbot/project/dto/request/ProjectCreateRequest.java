package com.verbot.project.dto.request;

import com.verbot.project.dto.ProjectFolder;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 创建项目请求体，对应 {@code java-api.yaml#ProjectCreateRequest}。
 */
public class ProjectCreateRequest {

    @NotBlank(message = "不能为空")
    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    /** 主文件夹路径（兼容旧调用；folders 非空时以 folders 主文件夹为准仍要求非空）。 */
    @NotBlank(message = "不能为空")
    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String workspacePath;

    /** LA-13（additive）：多文件夹集合 [{path, primary}]；缺省等价单文件夹。 */
    @Size(max = 20)
    @Valid
    private List<ProjectFolder> folders;

    public List<ProjectFolder> getFolders() {
        return folders;
    }

    public void setFolders(List<ProjectFolder> folders) {
        this.folders = folders;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }
}
