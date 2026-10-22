package com.verbot.file.dto.response;

/**
 * 目录项（仅目录，不含文件），对应 {@code java-api.yaml#FileBrowseEntry}。
 *
 * <p>用途：工作区路径选择器逐级浏览服务端本地目录。**只暴露目录元数据**，
 * 不返回文件列表与文件内容，避免通过该接口读取用户数据。</p>
 */
public class FileBrowseEntry {

    /** 目录名（不含父路径）。 */
    private String name;

    /** 目录绝对路径。 */
    private String path;

    /** 是否为盘符根（Windows 盘符列表场景为 true）。 */
    private Boolean isDrive;

    public FileBrowseEntry() {
    }

    public FileBrowseEntry(String name, String path, Boolean isDrive) {
        this.name = name;
        this.path = path;
        this.isDrive = isDrive;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }

    public Boolean getIsDrive() {
        return isDrive;
    }

    public void setIsDrive(Boolean isDrive) {
        this.isDrive = isDrive;
    }
}
