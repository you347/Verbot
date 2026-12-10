package com.verbot.workspace.dto.response;

/**
 * 工作区路径解析结果（{@code POST /api/v1/workspaces/resolve}，additive）。
 *
 * <p>字段说明（对外 snake_case，由 Jackson 全局策略映射）：</p>
 * <ul>
 *   <li>{@code input_path}：调用方传入的原值（回显，便于前端诊断）；</li>
 *   <li>{@code normalized_path}：规范化后的最终工作区（容器路径），后续 {@code workspace_path}
 *       一律传这个值；空串 = 未选择（默认工作区，首次发送时创建）；</li>
 *   <li>{@code display_path}：UI 展示用路径（当前与 normalized_path 同值）；</li>
 *   <li>{@code host_path}：宿主机可打开的绝对路径（容器部署经 host-root 反向映射；
 *       开发机与 normalized_path 同值）。仅用于「打开资源管理器」，不参与 Agent 路径。</li>
 * </ul>
 *
 * <p>越界（不在宿主根/容器根/白名单内）由控制器返回 40301，本 DTO 不含任何宿主根信息。</p>
 */
public class WorkspaceResolveData {

    private String inputPath;

    private String normalizedPath;

    private String displayPath;

    private String hostPath;

    public WorkspaceResolveData() {
    }

    public WorkspaceResolveData(String inputPath, String normalizedPath, String displayPath,
                                String hostPath) {
        this.inputPath = inputPath;
        this.normalizedPath = normalizedPath;
        this.displayPath = displayPath;
        this.hostPath = hostPath;
    }

    public String getInputPath() {
        return inputPath;
    }

    public void setInputPath(String inputPath) {
        this.inputPath = inputPath;
    }

    public String getNormalizedPath() {
        return normalizedPath;
    }

    public void setNormalizedPath(String normalizedPath) {
        this.normalizedPath = normalizedPath;
    }

    public String getDisplayPath() {
        return displayPath;
    }

    public void setDisplayPath(String displayPath) {
        this.displayPath = displayPath;
    }

    public String getHostPath() {
        return hostPath;
    }

    public void setHostPath(String hostPath) {
        this.hostPath = hostPath;
    }
}