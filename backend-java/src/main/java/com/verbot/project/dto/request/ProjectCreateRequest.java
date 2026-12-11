package com.verbot.project.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 创建项目请求体，对应 {@code java-api.yaml#ProjectCreateRequest}。
 */
public class ProjectCreateRequest {

    @NotBlank(message = "不能为空")
    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    @NotBlank(message = "不能为空")
    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String workspacePath;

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
