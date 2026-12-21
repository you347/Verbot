package com.verbot.project.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 项目关联文件夹（LA-13 / §18）：{@code {path, primary}}。
 *
 * <p>一个项目恰好一个主文件夹（primary=true，镜像到 projects.workspace_path），
 * 其余为可读写关联文件夹。</p>
 */
public class ProjectFolder {

    @NotBlank(message = "文件夹路径不能为空")
    @Size(max = 500, message = "文件夹路径不能超过 500 个字符")
    private String path;

    private Boolean primary;

    public ProjectFolder() {
    }

    public ProjectFolder(String path, Boolean primary) {
        this.path = path;
        this.primary = primary;
    }

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }

    public Boolean getPrimary() {
        return primary;
    }

    public void setPrimary(Boolean primary) {
        this.primary = primary;
    }

    public boolean isPrimary() {
        return Boolean.TRUE.equals(primary);
    }
}
