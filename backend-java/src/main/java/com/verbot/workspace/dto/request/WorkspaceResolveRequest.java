package com.verbot.workspace.dto.request;

/**
 * 工作区路径解析请求体（{@code POST /api/v1/workspaces/resolve}，additive）。
 *
 * <p>用途：把用户在「原生文件夹选择器 / 浏览器目录树 / 手动输入」里拿到的路径交给后端，
 * 由后端完成「宿主 → 容器」映射与白名单校验，前端不再自行拼接容器路径。</p>
 *
 * <p>{@code path} 可为空：表示「用户未选择」，后端返回空 normalized_path，
 * 真正的时间戳工作区在首次发送消息时才创建。</p>
 */
public class WorkspaceResolveRequest {

    /** 用户选择的路径（宿主绝对路径 / 容器绝对路径；空白 = 未选择）。 */
    private String path;

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }
}